"""WeCom (Enterprise WeChat) QR login adapter implementing the QrLoginProvider protocol."""

from .errors import ProviderError, ERROR_CODE_MAP
from .provider import QrLoginProvider, WecomProvider, UserIdentity
from .config import WecomSettings, EnvCredentialsService

__all__ = [
    "QrLoginProvider",
    "WecomProvider",
    "UserIdentity",
    "ProviderError",
    "ERROR_CODE_MAP",
    "WecomSettings",
    "EnvCredentialsService",
]
