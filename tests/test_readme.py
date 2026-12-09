"""AC4: README documents the 3 WeCom admin console items (README content asserted, not claimed)."""

from pathlib import Path

README = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")


README_LOWER = README.lower()


def test_readme_mentions_trusted_domain():
    assert "可信域名" in README and "trusted domain" in README_LOWER


def test_readme_mentions_trusted_ip():
    assert "可信IP" in README.replace("可信 IP", "可信IP") and "trusted ip" in README_LOWER


def test_readme_mentions_application_visibility_scope():
    assert "可见范围" in README and "visibility scope" in README_LOWER


def test_readme_contains_no_credential_values():
    import conftest

    for literal in (conftest.SECRET_VALUE, conftest.TOKEN_VALUE, conftest.CORP_ID):
        assert literal not in README


def test_readme_documents_integration_points():
    assert "Integration points" in README
