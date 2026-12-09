"""Retry policy: only timeouts and 5xx are retried, at most 2 times; timeout is 5s."""

import httpx
import pytest

import conftest
from wecom_qr_login.errors import HTTP_ERROR, TIMEOUT, ProviderError
from wecom_qr_login.provider import (
    MAX_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
)

def test_policy_constants():
    assert REQUEST_TIMEOUT_SECONDS == 5.0
    assert MAX_RETRIES == 2


async def test_default_client_timeout_is_5s(provider):
    # The provider-built default client (no injected http_client) carries the
    # 5-second timeout from the ticket scope — deleting the timeout from the
    # implementation turns this test red.
    provider._http = None
    client = await provider._client()
    assert client.timeout.connect == 5.0
    assert client.timeout.read == 5.0
    await provider.aclose()


async def test_5xx_retried_then_success(provider, mock):
    mock.userinfo_script = [
        {"http_status": 500, "errcode": -1, "errmsg": "internal error"},
        {"errcode": 0, "userid": conftest.USER_ID},
    ]
    result = await provider.exchange_code(conftest.CODE_VALUE)
    assert result.userid == conftest.USER_ID
    assert mock.calls["userinfo"] == 2  # first attempt 5xx, retry succeeded


async def test_persistent_5xx_raises_after_max_retries(provider, mock):
    mock.userinfo_script = [
        {"http_status": 500, "errcode": -1, "errmsg": "internal error"}
    ]  # script repeats the last payload
    with pytest.raises(ProviderError) as excinfo:
        await provider.exchange_code(conftest.CODE_VALUE)
    assert excinfo.value.code == HTTP_ERROR
    # 1 initial attempt + exactly 2 retries
    assert mock.calls["userinfo"] == 1 + MAX_RETRIES


async def test_timeout_retried_up_to_max_then_timeout_error(provider, mock):
    calls = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectTimeout("timed out", request=request)

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=httpx.Timeout(5.0)
    )
    await provider._http.aclose()
    provider._http = client

    with pytest.raises(ProviderError) as excinfo:
        await provider.exchange_code(conftest.CODE_VALUE)
    assert excinfo.value.code == TIMEOUT
    assert calls["n"] == 1 + MAX_RETRIES


async def test_client_4xx_not_retried(provider, mock):
    mock.userinfo_script = [{"http_status": 400, "errcode": -1, "errmsg": "bad request"}]
    with pytest.raises(ProviderError) as excinfo:
        await provider.exchange_code(conftest.CODE_VALUE)
    assert excinfo.value.code == HTTP_ERROR
    assert mock.calls["userinfo"] == 1  # no retry for 4xx


async def test_business_errcode_not_retried(provider, mock):
    mock.userinfo_script = [{"errcode": 60020, "errmsg": "ip not trusted"}]
    with pytest.raises(ProviderError) as excinfo:
        await provider.exchange_code(conftest.CODE_VALUE)
    assert excinfo.value.code == "source_ip_not_trusted"
    assert mock.calls["userinfo"] == 1  # errcode mapping is not retried
