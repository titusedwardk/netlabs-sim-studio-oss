"""sysmoISIM-SJA5 facts, including 5GS and TUAK."""
from .sysmo_sja2 import SysmoSja2Profile


class SysmoSja5Profile(SysmoSja2Profile):
    id = 'sysmo-sja5'
    name = 'sysmoISIM-SJA5'

    def score(self, iccid: str, atr: str, probes: dict[str, bool]) -> int:
        """Score issuer, known ATRs, and non-destructive proprietary/5GS evidence."""
        from pySim.sysmocom_sja2 import SysmocomSJA5
        from .base import Profile
        return (Profile.score(self, iccid, atr, probes)
                + (100 if atr.lower() in SysmocomSJA5._atrs else 0)
                + (45 if probes.get('system') and probes.get('fiveg') else 0))
