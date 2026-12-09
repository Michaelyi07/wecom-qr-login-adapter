# Verification Log — WeCom QR Login Adapter

All commands below were actually executed; outputs are the raw originals
(local absolute paths scrubbed to `<repo-root>`/`<home>` for privacy).
No fabricated sections: everything shown is what the run produced.

## Environment

- OS: Windows 10 (MINGW64_NT-10.0-19045, bash shell)
- Python: 3.13.14 (isolated venv created for this delivery)
- Dependencies (exact versions): httpx 0.29.0, redis 6.4.0, pytest 9.2.0,
  pytest-asyncio 1.5.0, fakeredis 2.41.0
- No real WeCom network calls: WeCom endpoints served by `httpx.MockTransport`,
  Redis provided by `fakeredis.aioredis` (in-process).
- No PostgreSQL/docker required by this ticket (adapter module; no DB tables).

## Full test suite

Command:

```
python -m pytest -v
```

Raw output:

```
<repo-venv>\Lib\site-packages\pytest_asyncio\plugin.py:306: PytestDeprecationWarning: The configuration option "asyncio_default_fixture_loop_scope" is unset.
The event loop scope for asynchronous fixtures will default to the fixture scope. Future versions of pytest-asyncio will default the loop scope for asynchronous fixtures to "function" scope. Set the default fixture loop scope explicitly in order to avoid unexpected behavior in the future. Valid fixture loop scopes are: "function", "class", "module", "package", "session". Set it to "fixture-scope" to keep the current behavior.

  warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))
============================= test session starts =============================
platform win32 -- Python 3.13.14, pytest-9.2.0, pluggy-1.7.0 -- <repo-venv>\Scripts\python.exe
cachedir: .pytest_cache
rootdir: <repo-root>
configfile: pytest.ini
testpaths: tests
plugins: anyio-4.16.0, asyncio-1.5.0
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collecting ... collected 34 items

tests/test_build_authorize_url.py::test_authorize_url_parameters PASSED  [  2%]
tests/test_build_authorize_url.py::test_authorize_url_escapes_special_characters PASSED [  5%]
tests/test_concurrency.py::test_ten_concurrent_logins_single_token_fetch PASSED [  8%]
tests/test_concurrency.py::test_cache_ttl_is_expires_in_minus_5_minutes PASSED [ 11%]
tests/test_concurrency.py::test_lock_renewal_survives_slow_fetch PASSED  [ 14%]
tests/test_config.py::test_from_env_requires_exactly_the_three_variables PASSED [ 17%]
tests/test_config.py::test_missing_env_var_is_rejected[APP_WECOM_CORP_ID] PASSED [ 20%]
tests/test_config.py::test_missing_env_var_is_rejected[APP_WECOM_AGENT_ID] PASSED [ 23%]
tests/test_config.py::test_missing_env_var_is_rejected[APP_WECOM_SECRET_NAME] PASSED [ 26%]
tests/test_config.py::test_secret_resolved_via_credentials_service_not_env_value PASSED [ 29%]
tests/test_exchange_paths.py::test_success_returns_userid PASSED         [ 32%]
tests/test_exchange_paths.py::test_invalid_code_maps_to_invalid_code PASSED [ 35%]
tests/test_exchange_paths.py::test_token_expired_auto_refresh_and_retry_once PASSED [ 38%]
tests/test_exchange_paths.py::test_second_token_expiry_fails_without_loop PASSED [ 41%]
tests/test_exchange_paths.py::test_non_member_maps_to_provider_user_not_member PASSED [ 44%]
tests/test_exchange_paths.py::test_identity_without_userid_or_openid_is_provider_error PASSED [ 47%]
tests/test_exchange_paths.py::test_gettoken_42001_invalidates_cache_and_retries_once PASSED [ 50%]
tests/test_exchange_paths.py::test_gettoken_persistent_42001_fails_without_loop PASSED [ 52%]
tests/test_exchange_paths.py::test_cached_token_skips_token_fetch PASSED [ 55%]
tests/test_log_redaction.py::test_no_token_or_secret_in_logs PASSED      [ 58%]
tests/test_log_redaction.py::test_redact_filter_scrubs_registered_values PASSED [ 61%]
tests/test_log_redaction.py::test_redact_url_scrubs_sensitive_query_params PASSED [ 64%]
tests/test_readme.py::test_readme_mentions_trusted_domain PASSED         [ 67%]
tests/test_readme.py::test_readme_mentions_trusted_ip PASSED             [ 70%]
tests/test_readme.py::test_readme_mentions_application_visibility_scope PASSED [ 73%]
tests/test_readme.py::test_readme_contains_no_credential_values PASSED   [ 76%]
tests/test_readme.py::test_readme_documents_integration_points PASSED    [ 79%]
tests/test_retry_policy.py::test_policy_constants PASSED                 [ 82%]
tests/test_retry_policy.py::test_default_client_timeout_is_5s PASSED     [ 85%]
tests/test_retry_policy.py::test_5xx_retried_then_success PASSED         [ 88%]
tests/test_retry_policy.py::test_persistent_5xx_raises_after_max_retries PASSED [ 91%]
tests/test_retry_policy.py::test_timeout_retried_up_to_max_then_timeout_error PASSED [ 94%]
tests/test_retry_policy.py::test_client_4xx_not_retried PASSED           [ 97%]
tests/test_retry_policy.py::test_business_errcode_not_retried PASSED     [100%]

============================= 34 passed in 1.39s ==============================
```

## Per-AC gates (verify_gates.py: one focused pytest subset per acceptance criterion)

Command:

```
python verify_gates.py
```

Raw output:

```
[PASS] AC1: mock tests cover success / invalid code / token-expired auto retry / non-member and pass
       10 passed in 0.22s
[PASS] AC2: 10 concurrent login requests trigger only 1 access_token fetch (test assertion)
       2 passed in 0.25s
[PASS] AC3: access_token and secret values are not found in test logs
       3 passed in 0.10s
[PASS] AC4: README specifies the 3 items that need to be configured in the WeCom admin console
       5 passed in 0.07s
============================================================
ALL GATES: PASS
```

## What each gate proves (mechanism level)

- AC1: the four scripted WeCom paths are asserted against internal error codes
  and the returned userid. Non-member: an openid-only identity asserts
  `provider_user_not_member`; a second token expiry asserts failure with no
  further calls (no loop); the 42001 path asserts exactly 2 gettoken + 2
  getuserinfo calls (one refresh, one retry). The gettoken-side 42001 rule
  (cache invalidated, fetch retried exactly once, no loop) has its own tests.
- AC2: the token endpoint handler counts requests; 10 concurrent `exchange_code`
  calls (with 50 ms simulated token-endpoint latency so the Redis lock actually
  contends) assert `calls["token"] == 1`; all 10 receive the same userid. A
  separate test asserts the cache TTL equals `expires_in - 300`, and a third
  uses a fetch slower than the lock TTL (0.8 s fetch vs 0.3 s lock TTL) to
  prove the lock watchdog renewal keeps the single-refresh guarantee alive.
- AC3: `caplog` captures every record across success + all error paths and
  asserts the literal token/secret/code values appear in none of them. This
  caught a real leak during development (the HTTP client's own request logs
  embed `corpsecret`/`access_token`/`code` in the URL query string) — the
  adapter now installs a key-name-based URL redaction filter on the `httpx`
  logger (`redact.UrlQueryRedactFilter`), plus a value-registry filter
  (`RedactFilter`) attached to the source loggers as backstop.
- AC4: README content is asserted directly from disk (three console items with
  Chinese labels 可信域名 / 可信IP / 可见范围 present, and no credential values).
