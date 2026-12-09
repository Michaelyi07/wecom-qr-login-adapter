# -*- coding: utf-8 -*-
"""verify_gates.py — per-AC verification gates (pytest-subset mode).

每条 AC 跑一个聚焦 pytest 子集，报告真实 pytest summary 行；exit 0 仅当全过。
GATES 表按本单验收标准填（AC 描述 -> 测试节点名列表）。
"""
from __future__ import annotations

import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PY = sys.executable
GATES = [
    (
        "AC1: mock tests cover success / invalid code / token-expired auto retry / non-member and pass",
        [
            "tests/test_exchange_paths.py::test_success_returns_userid",
            "tests/test_exchange_paths.py::test_invalid_code_maps_to_invalid_code",
            "tests/test_exchange_paths.py::test_token_expired_auto_refresh_and_retry_once",
            "tests/test_exchange_paths.py::test_second_token_expiry_fails_without_loop",
            "tests/test_exchange_paths.py::test_non_member_maps_to_provider_user_not_member",
            "tests/test_exchange_paths.py::test_identity_without_userid_or_openid_is_provider_error",
            "tests/test_exchange_paths.py::test_gettoken_42001_invalidates_cache_and_retries_once",
            "tests/test_exchange_paths.py::test_gettoken_persistent_42001_fails_without_loop",
            "tests/test_exchange_paths.py::test_cached_token_skips_token_fetch",
            "tests/test_build_authorize_url.py::test_authorize_url_parameters",
        ],
    ),
    (
        "AC2: 10 concurrent login requests trigger only 1 access_token fetch (test assertion)",
        [
            "tests/test_concurrency.py::test_ten_concurrent_logins_single_token_fetch",
            "tests/test_concurrency.py::test_cache_ttl_is_expires_in_minus_5_minutes",
        ],
    ),
    (
        "AC3: access_token and secret values are not found in test logs",
        [
            "tests/test_log_redaction.py::test_no_token_or_secret_in_logs",
            "tests/test_log_redaction.py::test_redact_filter_scrubs_registered_values",
            "tests/test_log_redaction.py::test_redact_url_scrubs_sensitive_query_params",
        ],
    ),
    (
        "AC4: README specifies the 3 items that need to be configured in the WeCom admin console",
        [
            "tests/test_readme.py::test_readme_mentions_trusted_domain",
            "tests/test_readme.py::test_readme_mentions_trusted_ip",
            "tests/test_readme.py::test_readme_mentions_application_visibility_scope",
            "tests/test_readme.py::test_readme_contains_no_credential_values",
            "tests/test_readme.py::test_readme_documents_integration_points",
        ],
    ),
]


def main() -> None:
    ok_all = True
    for name, tests in GATES:
        nodeids = list(tests)
        r = subprocess.run([PY, "-m", "pytest", "-q", "--tb=short", *nodeids],
                           capture_output=True, text=True)
        lines = (r.stdout or "").strip().splitlines()
        summary = lines[-1] if lines else "(no output)"
        ok = r.returncode == 0
        ok_all = ok_all and ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {summary}")
    print("=" * 60)
    print("ALL GATES:", "PASS" if ok_all else "FAIL")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
