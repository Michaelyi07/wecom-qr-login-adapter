"""AC3: access_token and secret values never appear in test logs (all paths incl. errors)."""

import logging

import pytest

import conftest
from wecom_qr_login.redact import RedactFilter

SENSITIVE = [    conftest.TOKEN_VALUE,
    conftest.SECRET_VALUE,
    conftest.CODE_VALUE,
]


async def run_all_paths(provider, mock):
    # 1. success
    await provider.exchange_code(conftest.CODE_VALUE)
    # 2. token expired with retry (refresh path logs "token refreshed")
    mock.userinfo_script = [
        {"errcode": 42001, "errmsg": "access_token expired"},
        {"errcode": 0, "userid": conftest.USER_ID},
    ]
    await provider.exchange_code(conftest.CODE_VALUE)
    # 3. invalid code (error path)
    mock.userinfo_script = [{"errcode": 40029, "errmsg": "invalid code"}]
    with pytest.raises(Exception):
        await provider.exchange_code(conftest.CODE_VALUE)
    # 4. non-member (error path)
    mock.userinfo_script = [{"errcode": 0, "openid": conftest.OPENID_ONLY}]
    with pytest.raises(Exception):
        await provider.exchange_code(conftest.CODE_VALUE)


async def test_no_token_or_secret_in_logs(provider, mock, caplog):
    caplog.set_level(logging.DEBUG)
    await run_all_paths(provider, mock)

    messages = [r.getMessage() for r in caplog.records]
    assert messages, "expected at least one log record across the four paths"
    for value in SENSITIVE:
        for msg in messages:
            assert value not in msg, f"leaked literal value in log record: {msg!r}"


def test_redact_filter_scrubs_registered_values():
    logger = logging.getLogger("wecom_qr_login.test_redact_probe")
    redactor = RedactFilter()
    logger.addFilter(redactor)

    token, secret, code = "TOKEN_LIT_123", "SECRET_LIT_123", "CODE_LIT_123"
    for v in (token, secret, code):
        redactor.register(v)

    records: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger.addHandler(Capture())
    logger.setLevel(logging.DEBUG)

    logger.warning("token=%s secret=%s code=%s", token, secret, code)
    msg = records[0].getMessage()
    assert token not in msg and secret not in msg and code not in msg
    assert "[REDACTED]" in msg


def test_redact_url_scrubs_sensitive_query_params():
    from wecom_qr_login.redact import redact_url

    url = (
        "https://qyapi.weixin.qq.com/cgi-bin/gettoken"
        "?corpid=corp&corpsecret=" + conftest.SECRET_VALUE
    )
    scrubbed = redact_url(url)
    assert conftest.SECRET_VALUE not in scrubbed
    assert "corpid=corp" in scrubbed
