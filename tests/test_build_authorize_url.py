"""① build_authorize_url: appid (corp id), agentid, URL-encoded redirect_uri, state."""

from urllib.parse import parse_qs, urlparse

from wecom_qr_login.provider import AUTHORIZE_URL


def test_authorize_url_parameters(provider):
    url = provider.build_authorize_url(
        "https://app.example.com/login/callback?foo=bar&x=1",
        "csrf-state-001",
    )
    parsed = urlparse(url)
    assert parsed.scheme == "https"
    assert url.startswith(AUTHORIZE_URL)
    qs = parse_qs(parsed.query)

    assert qs["appid"] == ["wwCORP0000000TEST"]  # appid = corporate ID
    assert qs["agentid"] == ["1000002"]
    # redirect_uri must be URL-encoded (no raw ':' '/' '&' '?')
    assert qs["redirect_uri"] == ["https://app.example.com/login/callback?foo=bar&x=1"]
    assert qs["state"] == ["csrf-state-001"]
    # encoded form contains percent escapes, not raw separators
    raw_query = parsed.query
    assert "redirect_uri=https%3A%2F%2F" in raw_query


def test_authorize_url_escapes_special_characters(provider):
    url = provider.build_authorize_url("https://h.io/cb?a=1&b=2", "st&ate=x")
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    assert qs["redirect_uri"] == ["https://h.io/cb?a=1&b=2"]
    assert qs["state"] == ["st&ate=x"]
