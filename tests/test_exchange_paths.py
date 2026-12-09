"""AC1: four exchange_code paths (success / invalid code / token-expired retry / non-member)."""

import pytest

import conftest
from wecom_qr_login.errors import (
    INVALID_CODE,
    PROVIDER_USER_NOT_MEMBER,
    TOKEN_EXPIRED,
    ProviderError,
)

async def test_success_returns_userid(provider, mock):
    result = await provider.exchange_code(conftest.CODE_VALUE)
    assert result.userid == conftest.USER_ID
    # gettoken received corpid + corpsecret; getuserinfo received access_token + code
    token_calls = [q for q in mock.seen_queries if "token" in q]
    assert token_calls and json_contains(token_calls[0]["token"], "corpid", conftest.CORP_ID)
    assert json_contains(token_calls[0]["token"], "corpsecret", conftest.SECRET_VALUE)
    userinfo_calls = [q for q in mock.seen_queries if "userinfo" in q]
    assert json_contains(userinfo_calls[0]["userinfo"], "code", conftest.CODE_VALUE)


def json_contains(raw_json: str, key: str, value: str) -> bool:
    import json as _json

    return _json.loads(raw_json).get(key) == value


async def test_invalid_code_maps_to_invalid_code(provider, mock):
    mock.userinfo_script = [{"errcode": 40029, "errmsg": "invalid code"}]
    with pytest.raises(ProviderError) as excinfo:
        await provider.exchange_code(conftest.CODE_VALUE)
    assert excinfo.value.code == INVALID_CODE
    # A business errcode is never retried.
    assert mock.calls["userinfo"] == 1


async def test_token_expired_auto_refresh_and_retry_once(provider, mock, redis_holder=None):
    mock.userinfo_script = [
        {"errcode": 42001, "errmsg": "access_token expired"},
        {"errcode": 0, "userid": conftest.USER_ID},
    ]
    result = await provider.exchange_code(conftest.CODE_VALUE)
    assert result.userid == conftest.USER_ID
    # exactly one extra token fetch for the forced refresh, one userinfo retry
    assert mock.calls["token"] == 2  # initial + refresh
    assert mock.calls["userinfo"] == 2  # failed attempt + retried attempt


async def test_second_token_expiry_fails_without_loop(provider, mock):
    mock.userinfo_script = [
        {"errcode": 42001, "errmsg": "access_token expired"},
    ]
    with pytest.raises(ProviderError) as excinfo:
        await provider.exchange_code(conftest.CODE_VALUE)
    assert excinfo.value.code == TOKEN_EXPIRED
    assert excinfo.value.errcode == 42001
    # retry happened exactly once, then stopped
    assert mock.calls["token"] == 2
    assert mock.calls["userinfo"] == 2


async def test_non_member_maps_to_provider_user_not_member(provider, mock):
    # Identity resolved to openid only (no userid) => not an enterprise member.
    mock.userinfo_script = [{"errcode": 0, "openid": conftest.OPENID_ONLY}]
    with pytest.raises(ProviderError) as excinfo:
        await provider.exchange_code(conftest.CODE_VALUE)
    assert excinfo.value.code == PROVIDER_USER_NOT_MEMBER


async def test_identity_without_userid_or_openid_is_provider_error(provider, mock):
    # errcode=0 but neither userid nor openid: unexpected response shape,
    # NOT a non-member (that requires an openid-only identity).
    mock.userinfo_script = [{"errcode": 0, "errmsg": "ok"}]
    with pytest.raises(ProviderError) as excinfo:
        await provider.exchange_code(conftest.CODE_VALUE)
    assert excinfo.value.code == "provider_error"


async def test_gettoken_42001_invalidates_cache_and_retries_once(provider, mock):
    # gettoken itself reports an expired-token state: cache invalidated,
    # fetch retried exactly once, then the login succeeds.
    mock.token_script = [
        {"errcode": 42001, "errmsg": "access_token expired"},
        {"errcode": 0, "access_token": conftest.TOKEN_VALUE, "expires_in": conftest.EXPIRES_IN},
    ]
    result = await provider.exchange_code(conftest.CODE_VALUE)
    assert result.userid == conftest.USER_ID
    assert mock.calls["token"] == 2  # failed fetch + one retry, no loop


async def test_gettoken_persistent_42001_fails_without_loop(provider, mock):
    mock.token_script = [{"errcode": 42001, "errmsg": "access_token expired"}]
    with pytest.raises(ProviderError) as excinfo:
        await provider.exchange_code(conftest.CODE_VALUE)
    assert excinfo.value.code == TOKEN_EXPIRED
    assert mock.calls["token"] == 2  # initial + exactly one retry


async def test_cached_token_skips_token_fetch(provider, mock):
    await provider.exchange_code(conftest.CODE_VALUE)
    assert mock.calls["token"] == 1
    await provider.exchange_code(conftest.CODE_VALUE)
    # second login hits the Redis cache: still exactly one gettoken call
    assert mock.calls["token"] == 1
    assert mock.calls["userinfo"] == 2
