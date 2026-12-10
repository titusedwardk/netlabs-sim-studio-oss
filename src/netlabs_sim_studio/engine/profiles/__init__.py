"""Built-in card families and deterministic read-only detection."""
from .base import Profile
from .generic import GenericProfile
from .sysmo_sja2 import SysmoSja2Profile
from .sysmo_sja5 import SysmoSja5Profile
from .eastcompeace import EastcompeaceProfile

PROFILES = {p.id: p for p in (SysmoSja2Profile(), SysmoSja5Profile(), EastcompeaceProfile(), GenericProfile())}


def detect(iccid: str | None, atr: str, probes: dict[str, bool], override: str | None = None) -> Profile:
    """Use explicit override or the highest positive ICCID/ATR/SELECT evidence score."""
    if override is not None:
        if override not in PROFILES:
            raise ValueError(f'Unknown card profile: {override}.')
        return PROFILES[override]
    scored = [(p.score(iccid or '', atr, probes), p) for p in PROFILES.values() if p.id != 'generic']
    score, profile = max(scored, key=lambda item: item[0])
    return profile if score > 0 else PROFILES['generic']
