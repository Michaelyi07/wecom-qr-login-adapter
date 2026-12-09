# WeCom QR Login Adapter

Enterprise WeChat (WeCom) QR code login adapter implementing the `QrLoginProvider` protocol:
`build_authorize_url` (web QR login link) and `exchange_code` (code → member `userid`).

- Python 3.11+ / FastAPI-compatible async adapter module (httpx + redis)
- Token cache in Redis (`wecom:token:{corp_id}`) expiring 5 minutes before `expires_in`,
  with a distributed Redis lock so **only one** refresh runs across processes
- Explicit error mapping: 40029 → `invalid_code`, 42001 → auto refresh + exactly one retry
  (`token_expired` if it expires again), 60020 → `source_ip_not_trusted`,
  openid-only identity → `provider_user_not_member`
- Request timeout 5 s; retries only for timeouts and 5xx, at most 2 times
- Configuration only from environment variables + the credentials service
- No access_token / secret / code values ever reach logs (design + `RedactFilter` backstop)

All data fictional; no real personal or enterprise information; no client name.

## Layout

```
src/wecom_qr_login/
  provider.py    # QrLoginProvider protocol + WecomProvider implementation
  cache.py       # Redis token cache + single-refresh lock
  errors.py      # internal error codes + errcode mapping table
  config.py      # env-only settings + credentials service interface/stub
  redact.py      # log redaction (RedactFilter, redact_url)
tests/           # pytest suite (httpx MockTransport + fakeredis; no real WeCom calls)
```

## Run & test

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/Scripts/python -m pytest -v
.venv/Scripts/python verify_gates.py
```

No WeCom credentials or network access are needed: all WeCom HTTP calls run
through `httpx.MockTransport` and Redis is provided by `fakeredis` in tests.

Configuration (all three required, names fixed by contract):

| Env variable | Meaning |
|---|---|
| `APP_WECOM_CORP_ID` | WeCom corporate ID (appid) |
| `APP_WECOM_AGENT_ID` | WeCom application agentid |
| `APP_WECOM_SECRET_NAME` | *Name* of the application secret in the credentials service (never the value itself) |

## Error code mapping table

| WeCom errcode | Meaning | Internal code | Behaviour |
|---|---|---|---|
| 40029 | invalid code | `invalid_code` | raised immediately, not retried |
| 42001 | access_token expired | `token_expired` | cache invalidated, token refreshed under lock, user-identity call retried **exactly once**; a second expiry raises `token_expired` (no loop) |
| 60020 | source IP not in trusted list | `source_ip_not_trusted` | raised immediately, not retried |
| — | scanning user is not an enterprise member | `provider_user_not_member` | identity resolved to openid only (no `userid`) |
| other errcode | provider error | `provider_error` | raised with errcode detail, not retried |

Transport failures: timeout (5 s) and 5xx are retried at most 2 times, then
`timeout` / `http_error` is raised. 4xx and business errcodes are never retried.

## WeCom admin console setup (3 required items)

The following three items must be configured in the WeCom (企业微信) admin
console before QR login works:

1. **可信域名 / Trusted domain** — the application's web login authorization
   callback domain must be added to the app's trusted (authorised) domain list
   (应用详情 → 网页授权及JS-SDK → 可信域名). Otherwise the `redirect_uri` domain
   passed to `build_authorize_url` is rejected by WeCom and users cannot complete
   QR login.
2. **可信IP / Trusted IP** — the public egress IP addresses of the servers that
   call the WeCom server API (`gettoken` / `auth/getuserinfo`) must be added to
   the application's trusted IP list (应用详情 → 企业可信IP). Otherwise WeCom
   rejects server API calls with errcode 60020 (source IP not in trusted list).
3. **应用可见范围 / Application visibility scope** — the members allowed to use
   the application must be included in its visibility scope (应用详情 → 可见范围).
   A user outside the scope completes QR login as a non-member identity
   (openid only) and `exchange_code` fails with `provider_user_not_member`.

Credential values are never written into this README or any config file: the
secret is resolved at runtime by name via the credentials service.

## Integration points (S2-INFRA stubs)

| Dependency | Stub shape | Swap point |
|---|---|---|
| Credentials service (S2-INFRA) | `wecom_qr_login.config.CredentialsService` protocol; `EnvCredentialsService` resolves the secret by name from an env variable | replace the `credentials` argument passed to `WecomSettings` with the real service implementation — no provider change needed |
| Redis | token cache + refresh lock | any async client with `get`/`set`/`delete`/`ttl` (`redis.asyncio.Redis`, `fakeredis`) | pass the production `redis.asyncio.Redis` instance to `WecomProvider` |
| FastAPI callback wiring | login flow | instantiate `WecomProvider(settings, redis)` at startup | `build_authorize_url(redirect_uri, state)` renders the QR login link; `await exchange_code(code)` in the callback handler returns `UserIdentity.userid` for session creation |

## 口径说明（implementation choices where the ticket leaves room）

- Cache key is exactly `wecom:token:{corp_id}` as specified; the refresh lock
  lives at `wecom:lock:{corp_id}` (ticket names the lock mechanism, not the key).
- Single-refresh guarantee mechanics: the refresh lock is held with a watchdog
  auto-renewal while the token is being fetched (a slow fetch cannot let the
  lock expire mid-refresh and admit a second refresher); release is an atomic
  Lua compare-and-delete (best-effort GET+compare fallback on Redis servers
  without Lua support). Non-holder workers wait up to 15 s for the holder to
  publish the token, then fail with `TokenRefreshTimeout` rather than
  thundering-herd the token endpoint.
- 42001 auto-refresh-and-retry applies to both endpoints that can report it:
  a 42001 from the token-authenticated call (`auth/getuserinfo`) triggers cache
  invalidation, refresh and exactly one retry; a 42001 arriving from `gettoken`
  itself invalidates the cache and retries the fetch exactly once (no loop).
- `exchange_code` returns a typed `UserIdentity(userid=...)` dataclass; the
  full provider response is intentionally not surfaced to keep the adapter
  surface minimal. An errcode=0 response carrying `openid` only is a non-member
  (`provider_user_not_member`); an errcode=0 response with neither `userid`
  nor `openid` is an unexpected response (`provider_error`).
- "Retry at most 2 times" is interpreted as 1 initial attempt + 2 retries
  (3 attempts total) for timeouts and 5xx.

## Testing notes

- AC mapping: four mock paths + concurrency + log redaction + README checks are
  asserted in `tests/` (`test_exchange_paths.py`, `test_concurrency.py`,
  `test_log_redaction.py`, `test_retry_policy.py`, `test_build_authorize_url.py`,
  `test_config.py`, `test_readme.py`).
- The 10-concurrency test uses a token endpoint latency of 50 ms so the Redis
  lock contention genuinely interleaves; the assertion is that exactly one
  `gettoken` request is served regardless.
