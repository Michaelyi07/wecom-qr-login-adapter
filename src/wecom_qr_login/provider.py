"""WecomProvider: Enterprise WeChat QR login adapter on the QrLoginProvider protocol.

Endpoints (WeCom server API):
- token:        GET https://qyapi.weixin.qq.com/cgi-bin/gettoken?corpid=...&corpsecret=...
- user identity: GET https://qyapi.weixin.qq.com/cgi-bin/auth/getuserinfo?access_token=...&code=...

Behaviour per ticket scope:
- build_authorize_url: web QR login URL with appid (corp id), agentid,
  URL-encoded redirect_uri and state.
- exchange_code: resolve access_token (Redis cache, single-refresh lock),
  then fetch userid; an openid-only (non-member) identity fails with
  ``provider_user_not_member``.
- error mapping: 40029 -> invalid_code, 42001 -> auto refresh + exactly one
  retry (token_expired if it expires again), 60020 -> source_ip_not_trusted.
- requests: 5s timeout, retries only for timeouts and 5xx, at most 2 retries.
- config: only APP_WECOM_CORP_ID / APP_WECOM_AGENT_ID / APP_WECOM_SECRET_NAME
  via the credentials service.
- logs: access_token / secret / code values never logged (RedactFilter backstop).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from .cache import RedisTokenCache
from .config import WecomSettings
from .errors import (
    HTTP_ERROR,
    PROVIDER_ERROR,
    TIMEOUT,
    TOKEN_EXPIRED,
    ProviderError,
)
from .redact import RedactFilter, install_url_query_redaction, redact_url

logger = logging.getLogger(__name__)

AUTHORIZE_URL = "https://login.work.weixin.qq.com/wwlogin/sso/login"
TOKEN_URL = "https://qyapi.weixin.qq.com/cgi-bin/gettoken"
USER_INFO_URL = "https://qyapi.weixin.qq.com/cgi-bin/auth/getuserinfo"

REQUEST_TIMEOUT_SECONDS = 5.0
MAX_RETRIES = 2  # only for timeouts and 5xx

WECOM_OK = 0
WECOM_TOKEN_EXPIRED = 42001


@dataclass(frozen=True)
class UserIdentity:
    """Successful exchange result: the member's userid within the corp."""

    userid: str


class QrLoginProvider(Protocol):
    """Protocol every QR-login provider adapter must satisfy."""

    def build_authorize_url(self, redirect_uri: str, state: str) -> str: ...

    async def exchange_code(self, code: str) -> UserIdentity: ...


class WecomProvider:
    def __init__(
        self,
        settings: WecomSettings,
        redis,  # async redis-compatible client (cache + refresh lock)
        http_client: httpx.AsyncClient | None = None,
        redactor: RedactFilter | None = None,
    ) -> None:
        self._settings = settings
        self._cache = RedisTokenCache(redis, settings.corp_id)
        self._http = http_client
        self._owns_http = http_client is None
        if redactor is None:
            redactor = RedactFilter()
        # Attach to the SOURCE loggers of this package: logger-level filters
        # only run on records logged through that logger itself (records that
        # merely propagate to root never pass root's logger filters).
        for lg_name in (__name__, "wecom_qr_login.cache"):
            lg = logging.getLogger(lg_name)
            if redactor not in lg.filters:
                lg.addFilter(redactor)
        # Belt-and-suspenders: also attach to existing root handlers.
        for h in logging.getLogger().handlers:
            if redactor not in h.filters:
                h.addFilter(redactor)
        self._redactor = redactor
        # The HTTP client logs every request URL (which carries corpsecret /
        # access_token / code in the query string): scrub those values at the
        # source logger so they never reach any handler.
        install_url_query_redaction("httpx")

    async def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=httpx.Timeout(REQUEST_TIMEOUT_SECONDS))
        return self._http

    async def aclose(self) -> None:
        if self._owns_http and self._http is not None:
            await self._http.aclose()

    # -- ① authorize URL ------------------------------------------------

    def build_authorize_url(self, redirect_uri: str, state: str) -> str:
        """WeCom web QR login URL.

        Parameters exactly as the ticket scope requires: appid (corp id),
        agentid, redirect_uri (URL-encoded), state. ``login_type=CorpApp``
        selects the corporate-app login page.
        """
        return (
            f"{AUTHORIZE_URL}"
            f"?login_type=CorpApp"
            f"&appid={quote(self._settings.corp_id, safe='')}"
            f"&agentid={quote(self._settings.agent_id, safe='')}"
            f"&redirect_uri={quote(redirect_uri, safe='')}"
            f"&state={quote(state, safe='')}"
        )

    # -- HTTP with timeout/retry policy ---------------------------------

    async def _request(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        """GET with 5s timeout; retries only timeouts and 5xx, at most 2 times."""
        client = await self._client()
        last_error: Exception | None = None
        for attempt in range(1 + MAX_RETRIES):
            try:
                resp = await client.get(url, params=params)
            except httpx.TimeoutException as exc:
                last_error = exc
                logger.warning(
                    "request timeout (attempt %d/%d): %s",
                    attempt + 1, 1 + MAX_RETRIES, redact_url(str(exc.request.url)) if exc.request else url,
                )
                if attempt < MAX_RETRIES:
                    continue
                raise ProviderError(TIMEOUT) from exc
            if resp.status_code >= 500:
                last_error = ProviderError(HTTP_ERROR, errcode=resp.status_code)
                logger.warning("upstream 5xx (attempt %d/%d)", attempt + 1, 1 + MAX_RETRIES)
                if attempt < MAX_RETRIES:
                    continue
                raise last_error
            if resp.status_code >= 400:
                # 4xx is a caller/contract problem: never retried.
                raise ProviderError(HTTP_ERROR, errcode=resp.status_code)
            data = resp.json()
            return data
        raise last_error  # pragma: no cover - defensive

    # -- token acquisition (cache + single-refresh lock) ----------------

    async def _fetch_token(self) -> tuple[str, int]:
        secret = await self._settings.get_app_secret()
        data = await self._request(
            TOKEN_URL,
            {"corpid": self._settings.corp_id, "corpsecret": secret},
        )
        if data.get("errcode", WECOM_OK) != WECOM_OK:
            raise ProviderError.from_wecom(data.get("errcode"), data.get("errmsg"))
        token = data["access_token"]
        expires_in = int(data["expires_in"])
        # Register literals so any accidental logging is scrubbed.
        self._redactor.register(token)
        self._redactor.register(secret)
        return token, expires_in

    async def _access_token(self) -> str:
        try:
            token, expires_in = await self._cache.get_or_refresh(self._fetch_token)
        except ProviderError as exc:
            if exc.code == TOKEN_EXPIRED and exc.errcode == WECOM_TOKEN_EXPIRED:
                # gettoken itself reported an expired-token state: invalidate
                # the cached entry and retry exactly once (no loop).
                await self._cache.invalidate()
                token, expires_in = await self._cache.get_or_refresh(self._fetch_token)
            else:
                raise
        if token is None:  # pragma: no cover - cache never stores None
            raise ProviderError(TOKEN_EXPIRED)
        self._redactor.register(token)
        return token

    async def _refresh_token(self) -> str:
        """Force refresh: drop the cache entry, then go through the lock path."""
        await self._cache.invalidate()
        return await self._access_token()

    # -- ② code exchange ------------------------------------------------

    async def _get_user_identity(self, token: str, code: str) -> dict[str, Any]:
        self._redactor.register(code)
        data = await self._request(USER_INFO_URL, {"access_token": token, "code": code})
        errcode = data.get("errcode", WECOM_OK)
        if errcode != WECOM_OK:
            raise ProviderError.from_wecom(errcode, data.get("errmsg"))
        return data

    async def exchange_code(self, code: str) -> UserIdentity:
        token = await self._access_token()
        try:
            data = await self._get_user_identity(token, code)
        except ProviderError as exc:
            if exc.code == TOKEN_EXPIRED and exc.errcode == WECOM_TOKEN_EXPIRED:
                # Auto-refresh, then retry exactly once; a second expiry fails.
                token = await self._refresh_token()
                data = await self._get_user_identity(token, code)
            else:
                raise
        userid = data.get("userid")
        if not userid:
            if data.get("openid"):
                # openid-only identity: the scanning user is not an enterprise member.
                raise ProviderError(
                    "provider_user_not_member",
                    errcode=None,
                    errmsg="identity resolved to openid only; not an enterprise member",
                )
            # errcode=0 with neither userid nor openid: unexpected response shape.
            raise ProviderError(PROVIDER_ERROR, errmsg="identity response has no userid/openid")
        return UserIdentity(userid=str(userid))
