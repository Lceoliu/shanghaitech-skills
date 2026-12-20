"""SKD-Epan: ShanghaiTech EPAN (Lenovo Filez) CLI & WebDAV mount package."""

from .client import (
    EpanClient,
    EpanEntry,
    EpanError,
    EpanRevision,
    EpanSearchHit,
    EpanUserInfo,
    SyncAction,
)

__all__ = [
    "EpanClient",
    "EpanEntry",
    "EpanError",
    "EpanRevision",
    "EpanSearchHit",
    "EpanUserInfo",
    "SyncAction",
]
__version__ = "0.2.0"
