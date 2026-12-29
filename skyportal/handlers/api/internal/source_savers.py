"""Backwards-compatible alias for ``top_contributors``."""

from .top_contributors import (
    ALLOWED_MODES,
    default_prefs,
)
from .top_contributors import (
    TopContributorsHandler as SourceSaverHandler,
)

__all__ = ["ALLOWED_MODES", "SourceSaverHandler", "default_prefs"]
