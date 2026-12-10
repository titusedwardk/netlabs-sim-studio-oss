"""sysmoISIM-SJA2 facts; no DF.5GS and no admin CREATE under USIM."""
from .base import Profile


class SysmoSja2Profile(Profile):
    id = 'sysmo-sja2'
    name = 'sysmoISIM-SJA2 (Magic)'
    prefixes = ('8988211',)
    sysmo = True

    def score(self, iccid: str, atr: str, probes: dict[str, bool]) -> int:
        """Score issuer, known ATRs, and non-destructive proprietary/5GS evidence."""
        from pySim.sysmocom_sja2 import SysmocomSJA2
        return (super().score(iccid, atr, probes)
                + (100 if atr.lower() in SysmocomSJA2._atrs else 0)
                + (25 if probes.get('system') and probes.get('isim') and not probes.get('fiveg') else 0))
