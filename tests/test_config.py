"""Config: only the three env vars; secret resolved via the credentials service."""

import pytest

import conftest
from wecom_qr_login.config import WecomSettings


def test_from_env_requires_exactly_the_three_variables():
    full = {
        "APP_WECOM_CORP_ID": conftest.CORP_ID,
        "APP_WECOM_AGENT_ID": conftest.AGENT_ID,
        "APP_WECOM_SECRET_NAME": conftest.SECRET_NAME,
    }
    s = WecomSettings.from_env(full)
    assert s.corp_id == conftest.CORP_ID
    assert s.agent_id == conftest.AGENT_ID
    assert s.secret_name == conftest.SECRET_NAME


@pytest.mark.parametrize("missing", ["APP_WECOM_CORP_ID", "APP_WECOM_AGENT_ID", "APP_WECOM_SECRET_NAME"])
def test_missing_env_var_is_rejected(missing):
    env = {
        "APP_WECOM_CORP_ID": conftest.CORP_ID,
        "APP_WECOM_AGENT_ID": conftest.AGENT_ID,
        "APP_WECOM_SECRET_NAME": conftest.SECRET_NAME,
    }
    env.pop(missing)
    with pytest.raises(ValueError) as excinfo:
        WecomSettings.from_env(env)
    assert missing in str(excinfo.value)


async def test_secret_resolved_via_credentials_service_not_env_value():
    # Only the secret NAME is configured; the VALUE comes from the service.
    s = WecomSettings(
        corp_id=conftest.CORP_ID,
        agent_id=conftest.AGENT_ID,
        secret_name=conftest.SECRET_NAME,
    )

    class FailingEnvProbe:
        async def get_secret(self, name: str) -> str:
            raise AssertionError("env value must not be used as the secret")

    s.credentials = FailingEnvProbe()
    with pytest.raises(AssertionError):
        await s.get_app_secret()
