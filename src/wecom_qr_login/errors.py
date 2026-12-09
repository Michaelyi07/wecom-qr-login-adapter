"""Internal error codes and the WeCom errcode mapping table."""

from __future__ import annotations

# Internal error codes (stable API surface)
INVALID_CODE = "invalid_code"
TOKEN_EXPIRED = "token_expired"
SOURCE_IP_NOT_TRUSTED = "source_ip_not_trusted"
PROVIDER_USER_NOT_MEMBER = "provider_user_not_member"
PROVIDER_ERROR = "provider_error"
TIMEOUT = "timeout"
HTTP_ERROR = "http_error"

# WeCom errcode -> internal error code.
# 42001 is handled by the adapter itself (auto refresh + one retry) before
# surfacing as TOKEN_EXPIRED if the retried call expires again.
ERROR_CODE_MAP: dict[int, str] = {
    40029: INVALID_CODE,
    42001: TOKEN_EXPIRED,
    60020: SOURCE_IP_NOT_TRUSTED,
}


class ProviderError(Exception):
    """Raised when the WeCom login flow fails.

    ``code`` is one of the internal codes above (never the raw errcode).
    ``errcode`` / ``errmsg`` carry the provider-side detail for diagnostics.
    """

    def __init__(
        self,
        code: str,
        errcode: int | None = None,
        errmsg: str | None = None,
    ) -> None:
        self.code = code
        self.errcode = errcode
        self.errmsg = errmsg
        super().__init__(f"{code}" + (f" (errcode={errcode})" if errcode is not None else ""))

    @classmethod
    def from_wecom(cls, errcode: int, errmsg: str | None = None) -> "ProviderError":
        mapped = ERROR_CODE_MAP.get(errcode, PROVIDER_ERROR)
        return cls(mapped, errcode=errcode, errmsg=errmsg)
