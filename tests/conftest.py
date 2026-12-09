"""Shared fixtures: WeCom MockTransport with request counters + fakeredis."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import Counter
from typing import Any

import fakeredis.aioredis
import httpx
import pytest

from wecom_qr_login.config import WecomSettings
from wecom_qr_login.provider import WecomProvider

# Literal test values (fabricated). The log-redaction test asserts these
# never appear in captured logs.
CORP_ID = "wwCORP0000000TEST"
AGENT_ID = "1000002"
SECRET_NAME = "APP_WECOM_SECRET_NAME"
SECRET_VALUE = "TEST_SECRET_fabricated_0123456789abcdef"
TOKEN_VALUE = "TEST_TOKEN_fabricated_0123456789abcdef"
CODE_VALUE = "TEST_CODE_fabricated_0123456789abcdef"
USER_ID = "zhangsan"
OPENID_ONLY = "oOPENID_ONLY_NOT_MEMBER"

EXPIRES_IN = 7200


class WeComMock:
    """Scripted WeCom server: counts endpoint calls and returns canned payloads."""

    def __init__(self, *, token_latency: float = 0.0) -> None:
        self.calls: Counter[str] = Counter()
        self.token_latency = token_latency
        self.token_script: list[dict[str, Any]] = [
            {"errcode": 0, "errmsg": "ok", "access_token": TOKEN_VALUE, "expires_in": EXPIRES_IN}
        ]
        self.userinfo_script: list[dict[str, Any]] = [
            {"errcode": 0, "userid": USER_ID}
        ]
        self.seen_queries: list[dict[str, str]] = []

    def _count(self, name: str, params: dict[str, str]) -> None:
        self.calls[name] += 1
        self.seen_queries.append({name: json.dumps(params, sort_keys=True)})

    def _next_token_payload(self) -> dict[str, Any]:
        if len(self.token_script) == 1:
            return self.token_script[0]
        return self.token_script.pop(0)

    async def _token_handler(self, request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        self._count("token", params)
        if self.token_latency:
            await asyncio.sleep(self.token_latency)
        return httpx.Response(200, json=self._next_token_payload())

    def _next_userinfo_payload(self) -> dict[str, Any]:
        if len(self.userinfo_script) == 1:
            return self.userinfo_script[0]
        return self.userinfo_script.pop(0)

    async def _userinfo_handler(self, request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        self._count("userinfo", params)
        payload = self._next_userinfo_payload()
        status = payload.get("http_status", 200)
        body = {k: v for k, v in payload.items() if k != "http_status"}
        return httpx.Response(status, json=body)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(
            lambda request: self._route(request)
        )

    def _route(self, request: httpx.Request):
        path = request.url.path
        if path.endswith("/gettoken"):
            return self._token_handler(request)
        if path.endswith("/auth/getuserinfo"):
            return self._userinfo_handler(request)
        raise AssertionError(f"unexpected endpoint: {path}")


class RecordingSettings(WecomSettings):
    """Settings stub whose credentials service returns the fabricated secret."""

    def __init__(self) -> None:
        super().__init__(
            corp_id=CORP_ID,
            agent_id=AGENT_ID,
            secret_name=SECRET_NAME,
            credentials=_StaticCredentials(SECRET_VALUE),
        )


class _StaticCredentials:
    def __init__(self, value: str) -> None:
        self.value = value

    async def get_secret(self, name: str) -> str:
        assert name == SECRET_NAME
        return self.value


def make_provider(mock: WeComMock) -> tuple[WecomProvider, fakeredis.aioredis.FakeRedis]:
    redis = fakeredis.aioredis.FakeRedis()
    client = httpx.AsyncClient(transport=mock.transport(), timeout=httpx.Timeout(5.0))
    provider = WecomProvider(RecordingSettings(), redis, http_client=client)
    return provider, redis


@pytest.fixture
def mock() -> WeComMock:
    return WeComMock()


@pytest.fixture
async def provider(mock: WeComMock):
    p, redis = make_provider(mock)
    yield p
    await p.aclose()
