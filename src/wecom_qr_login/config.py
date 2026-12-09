"""Configuration read exclusively from environment variables.

WeCom application secret is never put into an environment variable directly:
only its *name* is configured (``APP_WECOM_SECRET_NAME``) and the value is
resolved through the credentials service (S2-INFRA). Until that ticket ships,
:class:`EnvCredentialsService` is the stub; the integration point is the
:class:`CredentialsService` protocol — swap the implementation at wiring time
without touching the provider.
"""

from __future__ import annotations

import os
from typing import Protocol


ENV_CORP_ID = "APP_WECOM_CORP_ID"
ENV_AGENT_ID = "APP_WECOM_AGENT_ID"
ENV_SECRET_NAME = "APP_WECOM_SECRET_NAME"


class CredentialsService(Protocol):
    """S2-INFRA credentials service interface (stub-first per ticket conventions)."""

    async def get_secret(self, name: str) -> str: ...


class EnvCredentialsService:
    """Stub: resolves the secret by name from an environment variable.

    Documents the S2-INFRA integration point; replaced by the real service
    at deployment wiring time.
    """

    async def get_secret(self, name: str) -> str:
        value = os.environ.get(name)
        if not value:
            raise ValueError(f"credentials service: secret not found for name={name!r}")
        return value


class WecomSettings:
    """Immutable settings snapshot; only reads the three configured env vars."""

    def __init__(
        self,
        corp_id: str,
        agent_id: str,
        secret_name: str,
        credentials: CredentialsService | None = None,
    ) -> None:
        self.corp_id = corp_id
        self.agent_id = agent_id
        self.secret_name = secret_name
        self.credentials = credentials or EnvCredentialsService()

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "WecomSettings":
        env = environ if environ is not None else os.environ
        missing = [k for k in (ENV_CORP_ID, ENV_AGENT_ID, ENV_SECRET_NAME) if not env.get(k)]
        if missing:
            raise ValueError(f"missing required environment variables: {', '.join(missing)}")
        return cls(
            corp_id=env[ENV_CORP_ID],
            agent_id=env[ENV_AGENT_ID],
            secret_name=env[ENV_SECRET_NAME],
        )

    async def get_app_secret(self) -> str:
        return await self.credentials.get_secret(self.secret_name)
