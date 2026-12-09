"""Redis token cache with a single-refresh lock (multi-process safe).

Key layout (per ticket scope):
- token cache: ``wecom:token:{corp_id}`` -> access_token value,
  TTL = expires_in - 300 (expires 5 minutes early).
- refresh lock: ``wecom:lock:{corp_id}`` -> holder UUID, SET NX PX.

Single-refresh guarantee: only the lock holder fetches a new token; the holder
auto-renews its lock (watchdog) so a slow token fetch cannot let the lock
expire mid-fetch and let a second process refresh concurrently. Other workers
wait on the cache and read the freshly written value (they never fetch).

Release is atomic (Lua compare-and-delete) so a holder can never delete a
successor's lock; when the Redis server has no Lua support (e.g. fakeredis
without lupa), a documented best-effort GET+compare+DELETE fallback is used.

Any Redis client exposing async ``get`` / ``set`` / ``delete`` / ``pexpire``
works (``redis.asyncio.Redis``, fakeredis).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Awaitable, Callable

logger = logging.getLogger(__name__)

TOKEN_KEY_TEMPLATE = "wecom:token:{corp_id}"
LOCK_KEY_TEMPLATE = "wecom:lock:{corp_id}"

# Refresh 5 minutes before the provider-side expiry.
EARLY_EXPIRY_SECONDS = 300

# Atomic compare-and-delete: release only if we still own the lock.
_RELEASE_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] "
    "then return redis.call('del', KEYS[1]) else return 0 end"
)
# Atomic compare-and-extend: renew only if we still own the lock.
_RENEW_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] "
    "then return redis.call('pexpire', KEYS[1], ARGV[2]) else return 0 end"
)


class TokenRefreshTimeout(TimeoutError):
    """Raised when a non-holder worker waits too long for the lock holder."""


class RedisTokenCache:
    def __init__(
        self,
        redis,  # async client with get/set/delete (redis.asyncio.Redis or fakeredis)
        corp_id: str,
        wait_timeout: float = 15.0,
        poll_interval: float = 0.05,
        lock_ttl_ms: int = 60_000,
    ) -> None:
        # Note: wait_timeout may exceed lock_ttl_ms safely — the holder's
        # watchdog keeps the lock alive during the fetch, and if the holder
        # dies the renewal stops and the lock expires after its own TTL, so
        # a waiter never waits on a dead-but-unexpired lock holder.
        self._redis = redis
        self._corp_id = corp_id
        self._wait_timeout = wait_timeout
        self._poll_interval = poll_interval
        self._lock_ttl_ms = lock_ttl_ms

    @property
    def token_key(self) -> str:
        return TOKEN_KEY_TEMPLATE.format(corp_id=self._corp_id)

    @property
    def lock_key(self) -> str:
        return LOCK_KEY_TEMPLATE.format(corp_id=self._corp_id)

    async def get(self) -> str | None:
        value = await self._redis.get(self.token_key)
        return value.decode() if isinstance(value, bytes) else value

    async def set(self, token: str, expires_in: int) -> int:
        ttl = max(expires_in - EARLY_EXPIRY_SECONDS, 1)
        await self._redis.set(self.token_key, token, ex=ttl)
        return ttl

    async def invalidate(self) -> None:
        await self._redis.delete(self.token_key)

    async def get_or_refresh(
        self, fetch: Callable[[], Awaitable[tuple[str, int]]]
    ) -> tuple[str, int]:
        """Return a cached or freshly fetched ``(token, expires_in)``.

        In multi-process deployments at most one caller runs ``fetch``;
        everyone else waits for the cache to be filled and returns the same
        token.
        """
        cached = await self.get()
        if cached is not None:
            return cached, -1  # expires_in unknown for cache hits; caller keeps cached token

        holder_token = uuid.uuid4().hex
        acquired = await self._redis.set(
            self.lock_key, holder_token, nx=True, px=self._lock_ttl_ms
        )
        if acquired:
            renew_stop = asyncio.Event()
            renewer = asyncio.create_task(
                self._renew_lock(holder_token, renew_stop)
            )
            try:
                # Double check: another holder may have filled the cache
                # between our first read and acquiring the lock.
                cached = await self.get()
                if cached is not None:
                    return cached, -1
                token, expires_in = await fetch()
                ttl = await self.set(token, expires_in)
                logger.info("token refreshed and cached (ttl=%ds)", ttl)
                return token, expires_in
            finally:
                renew_stop.set()
                renewer.cancel()
                try:
                    await renewer
                except (asyncio.CancelledError, Exception):
                    pass
                await self._release_lock(holder_token)
        # Not the holder: wait for the winner to publish the token.
        deadline = asyncio.get_running_loop().time() + self._wait_timeout
        while asyncio.get_running_loop().time() < deadline:
            cached = await self.get()
            if cached is not None:
                return cached, -1
            await asyncio.sleep(self._poll_interval)
        raise TokenRefreshTimeout(
            f"token cache not filled within {self._wait_timeout}s after refresh lock contention"
        )

    async def _renew_lock(self, holder_token: str, stop: asyncio.Event) -> None:
        """Watchdog: keep our lock alive while fetching, only while we own it."""
        interval = self._lock_ttl_ms / 1000 / 4
        while not stop.is_set():
            await asyncio.sleep(interval)
            if stop.is_set():
                return
            renewed = await self._compare_extend(self.lock_key, holder_token, self._lock_ttl_ms)
            if not renewed:
                return  # lock lost (expired/replaced): stop renewing
    async def _compare_extend(self, key: str, holder_token: str, ttl_ms: int) -> bool:
        try:
            return bool(await self._redis.eval(_RENEW_LUA, 1, key, holder_token, ttl_ms))
        except Exception as exc:
            if not _is_unsupported(exc):
                raise
            # No Lua support (e.g. fakeredis without lupa): best-effort
            # GET==holder then PEXPIRE; the compare window is documented.
            current = await self._redis.get(key)
            current = current.decode() if isinstance(current, bytes) else current
            if current == holder_token:
                await self._redis.pexpire(key, ttl_ms)
                return True
            return False

    async def _release_lock(self, holder_token: str) -> None:
        # Atomic compare-and-delete so we never release a successor's lock.
        try:
            await self._redis.eval(_RELEASE_LUA, 1, self.lock_key, holder_token)
        except Exception as exc:
            if not _is_unsupported(exc):
                raise
            # Best-effort fallback without Lua: compare then delete.
            current = await self._redis.get(self.lock_key)
            current = current.decode() if isinstance(current, bytes) else current
            if current == holder_token:
                await self._redis.delete(self.lock_key)


# Match exceptions raised when Lua scripting is unavailable: redis-py raises
# redis.exceptions.ResponseError ("unknown command"/"command not allowed");
# fakeredis without lupa raises its own error type for EVAL.
def _is_unsupported(exc: BaseException) -> bool:
    name = type(exc).__name__.lower()
    module = type(exc).__module__.lower()
    return "responseerror" in name or "unsupported" in name or "fakeredis" in module
