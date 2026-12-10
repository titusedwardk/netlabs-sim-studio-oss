"""Standards-only UICC profile."""
from .base import Profile


class GenericProfile(Profile):
    """Writes require readable, supported ARR access conditions."""
