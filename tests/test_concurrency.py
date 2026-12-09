"""AC2: 10 concurrent logins trigger exactly one access_token fetch; all get the same token; TTL = expires_in - 300."""

import asyncio

import pytest

import conftest
from wecom_qr_login.cache import EARLY_EXPIRY_SECONDS

async def test_ten_concurrent_logins_single_token_fetch(provider, mock):
    # Simulate real fetch latency so contention actually interleaves.
    mock.token_latency = 0.05

    results = await asyncio.gather(
        *(provider.exchange_code(f"code-{i}") for i in range(10))
    )
    assert mock.calls["token"] == 1  # exactly ONE access_token fetch
    assert all(r.userid == conftest.USER_ID for r in results)


async def test_cache_ttl_is_expires_in_minus_5_minutes(provider, mock):
    await provider.exchange_code(conftest.CODE_VALUE)
    ttl = await provider._cache._redis.ttl("wecom:token:" + conftest.CORP_ID)
    assert ttl <= conftest.EXPIRES_IN - EARLY_EXPIRY_SECONDS
    assert ttl > conftest.EXPIRES_IN - EARLY_EXPIRY_SECONDS - 5  # set just now


async def test_lock_renewal_survives_slow_fetch(provider, mock):
    # Fetch slower than the lock TTL: without the watchdog renewal the lock
    # would expire mid-fetch and a second worker could refresh concurrently.
    from wecom_qr_login.cache import RedisTokenCache

    slow_cache = RedisTokenCache(provider._cache._redis, conftest.CORP_ID,
                                 lock_ttl_ms=300, poll_interval=0.01,
                                 wait_timeout=3.0)
    provider._cache = slow_cache
    mock.token_latency = 0.8  # fetch takes ~0.8s > 0.3s lock TTL

    results = await asyncio.gather(
        *(provider.exchange_code(f"code-{i}") for i in range(10))
    )
    assert mock.calls["token"] == 1  # single refresh despite TTL expiring mid-fetch
    assert all(r.userid == conftest.USER_ID for r in results)
