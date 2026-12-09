"""Log redaction: guarantees access_token / secret / code values never reach logs."""

from __future__ import annotations

import logging
import re
from typing import Iterable

_REDACTED = "[REDACTED]"

# URL query parameters whose values must never be logged.
SENSITIVE_QUERY_KEYS = ("access_token", "corpsecret", "secret", "code")


def redact_url(url: str) -> str:
    """Return ``url`` with sensitive query parameter values replaced.

    Example: https://qyapi.weixin.qq.com/cgi-bin/gettoken?corpid=corp&corpsecret=SEC
          -> https://qyapi.weixin.qq.com/cgi-bin/gettoken?corpid=corp&corpsecret=[REDACTED]
    """
    if "?" not in url:
        return url
    base, _, query = url.partition("?")
    parts = []
    for chunk in query.split("&"):
        key, sep, value = chunk.partition("=")
        if key.lower() in SENSITIVE_QUERY_KEYS and value:
            parts.append(f"{key}={_REDACTED}")
        else:
            parts.append(chunk)
    return base + "?" + "&".join(parts)


class RedactFilter(logging.Filter):
    """Logging filter that scrubs registered sensitive values out of records.

    The provider registers every token/secret/code literal it handles via
    :meth:`register`; any occurrence in the formatted message (or record args)
    is replaced with ``[REDACTED]`` before the record reaches any handler.
    This is a backstop on top of "never log secrets by design".
    """

    def __init__(self, values: Iterable[str] = ()) -> None:
        super().__init__()
        self._values: set[str] = set(v for v in values if v)

    def register(self, value: str) -> None:
        if value:
            self._values.add(value)

    def _scrub(self, text: str) -> str:
        for value in self._values:
            if value in text:
                text = text.replace(value, _REDACTED)
        return text

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        record.msg = self._scrub(str(record.msg))
        record.args = self._scrub_args(record.args)
        return True

    def _scrub_args(self, args):
        """Scrub args; non-str objects (e.g. httpx.URL) are replaced by their
        scrubbed str form so %s formatting renders redacted values."""
        if args is None:
            return args
        items = args if isinstance(args, tuple) else (args,)
        out = []
        for a in items:
            text = str(a)
            if any(v in text for v in self._values):
                out.append(self._scrub(text))
            else:
                out.append(a)
        return tuple(out) if isinstance(args, tuple) else out[0]


# Matches URLs with sensitive query params, used as a last-resort scrub for
# free-form text (e.g. exception messages from httpx that embed a URL).
_URL_WITH_SENSITIVE_QUERY = re.compile(
    r"https?://\S*[\?&](?:" + "|".join(SENSITIVE_QUERY_KEYS) + r")=\S+",
    re.IGNORECASE,
)


def scrub_free_text(text: str) -> str:
    """Replace sensitive query values inside arbitrary text (best effort)."""
    return _URL_WITH_SENSITIVE_QUERY.sub(
        lambda m: redact_url(m.group(0)), text
    )


class UrlQueryRedactFilter(logging.Filter):
    """Scrub URLs with sensitive query params out of any log record.

    Key-name based (not value-registry based), so it also catches records
    emitted before the sensitive value has been registered — e.g. the HTTP
    client's own request logs, which embed ``corpsecret``/``access_token``/
    ``code`` in the URL query string.
    """

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        # The URL is usually carried in record.args (e.g. httpx logs
        # "HTTP Request: %s %s %s" with an httpx.URL object as arg), so
        # scrub msg AND args by key name, replacing non-str objects with
        # their scrubbed str form.
        record.msg = scrub_free_text(str(record.msg))
        args = record.args
        if args is None:
            return True
        items = args if isinstance(args, tuple) else (args,)
        out = []
        for a in items:
            text = str(a)
            if any(k in text for k in SENSITIVE_QUERY_KEYS):
                out.append(scrub_free_text(text))
            else:
                out.append(a)
        record.args = tuple(out) if isinstance(args, tuple) else out[0]
        return True


def install_url_query_redaction(logger_name: str = "httpx") -> UrlQueryRedactFilter:
    """Install the URL scrubbing filter on a logger exactly once (idempotent)."""
    lg = logging.getLogger(logger_name)
    existing = getattr(lg, "_wecom_url_redact_filter", None)
    if existing is None:
        existing = UrlQueryRedactFilter()
        lg._wecom_url_redact_filter = existing
        lg.addFilter(existing)
    return existing
