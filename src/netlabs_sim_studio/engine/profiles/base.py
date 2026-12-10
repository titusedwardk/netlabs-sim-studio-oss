"""Profile facts, standard read coverage, and conservative write capability policy."""
from __future__ import annotations

from typing import TYPE_CHECKING
from netlabs_sim_studio.api import Capability as C, CapabilityState
if TYPE_CHECKING:
    from ..base import BaseSession

USIM = 'MF/ADF.USIM/'
ISIM = 'MF/ADF.ISIM/'
FIVEG = USIM + 'DF.5GS/'
SYSTEM = 'MF/DF.SYSTEM/'
STANDARD_PATHS = [
    'MF/EF.ICCID', 'MF/EF.PL', 'MF/EF.ARR',
    *[USIM + 'EF.' + name for name in (
        'IMSI', 'AD', 'ACC', 'SPN', 'MSISDN', 'HPLMNwAcT', 'OPLMNwAcT',
        'PLMNwAcT', 'EHPLMN', 'FPLMN', 'LOCI', 'PSLOCI', 'EPSLOCI',
        'UST', 'EST', 'ARR', 'LI', 'HPPLMN')],
    *[ISIM + 'EF.' + name for name in ('IST', 'IMPI', 'IMPU', 'DOMAIN', 'PCSCF', 'AD', 'ARR')],
    *[FIVEG + 'EF.' + name for name in (
        '5GS3GPPLOCI', '5GSN3GPPLOCI', 'SUCI_Calc_Info', 'Routing_Indicator')],
]
TARGETS = {
    C.WRITE_IMSI: [USIM + 'EF.IMSI'], C.WRITE_ICCID: ['MF/EF.ICCID'],
    C.WRITE_MSISDN: [USIM + 'EF.MSISDN'], C.WRITE_SPN: [USIM + 'EF.SPN'],
    C.WRITE_AD: [USIM + 'EF.AD', ISIM + 'EF.AD'], C.WRITE_ACC: [USIM + 'EF.ACC'],
    C.WRITE_PLMN_LISTS: [USIM + 'EF.' + n for n in ('HPLMNwAcT', 'OPLMNwAcT', 'PLMNwAcT', 'FPLMN')],
    C.WRITE_EHPLMN: [USIM + 'EF.EHPLMN'],
    C.RESET_LOCI: [USIM + 'EF.' + n for n in ('LOCI', 'PSLOCI', 'EPSLOCI')] + [FIVEG + 'EF.5GS3GPPLOCI', FIVEG + 'EF.5GSN3GPPLOCI'],
    C.WRITE_SERVICES: [USIM + 'EF.UST', USIM + 'EF.EST', ISIM + 'EF.IST'],
    C.ISIM: [ISIM + 'EF.' + n for n in ('IMPI', 'IMPU', 'DOMAIN', 'PCSCF', 'P-CSCF')],
    C.WRITE_SUCI: [FIVEG + 'EF.SUCI_Calc_Info', FIVEG + 'EF.Routing_Indicator'],
    C.WRITE_AUTH_KEYS: [SYSTEM + 'EF.' + n for n in ('USIM_AUTH_KEY', 'USIM_AUTH_KEY_2G', 'SIM_AUTH_KEY', 'ISIM_AUTH_KEY', 'ISIM_AUTH_KEY_2G')]
        + [USIM + 'EF.USIM_AUTH_KEY', USIM + 'EF.USIM_AUTH_KEY_2G', ISIM + 'EF.ISIM_AUTH_KEY', ISIM + 'EF.ISIM_AUTH_KEY_2G'],
    C.WRITE_MILENAGE_CONSTANTS: [SYSTEM + 'EF.MILENAGE_CFG'],
    C.WRITE_SQN_CONFIG: [SYSTEM + 'EF.USIM_SQN', USIM + 'EF.USIM_SQN', ISIM + 'EF.ISIM_SQN'],
}


def is_secret(path: str) -> bool:
    """Treat proprietary/PIN/key EFs as secrets even when the caller omits its flag."""
    name = path.upper()
    leaf = name.rsplit('/', 1)[-1]
    numeric = len(leaf) == 4 and all(c in '0123456789ABCDEF' for c in leaf)
    return (numeric or 'DF.SYSTEM/' in name or '/A515/' in name or
            any(word in name for word in ('AUTH_KEY', 'AUTHKEY', 'EF.KEYS', 'EF.KEYSPS',
                                         'EF.CHV', 'EF.ADM', 'EF.PIN', 'EF.PUK',
                                         'EF.GBA_', '_SQN', 'EPSNSC', '5GS3GPPNSC', '5GSN3GPPNSC')))


def capability_for(path: str) -> C | None:
    """Identify the minimum write capability associated with a supported path."""
    for capability, targets in TARGETS.items():
        if path in targets:
            return capability
    return None


def update_rule(access: dict[str, str]) -> str:
    """Normalize the subset of ARR rules that the policy can enforce safely."""
    return access.get('update', 'unknown').upper()


class Profile:
    """Card family facts, combined with observed file presence and access rules."""
    id = 'generic'
    name = 'Generic UICC'
    prefixes: tuple[str, ...] = ()
    sysmo = False

    def score(self, iccid: str, atr: str, probes: dict[str, bool]) -> int:
        """Score non-destructive identity evidence; zero means no family evidence."""
        return 60 if any(iccid.startswith(p) for p in self.prefixes) else 0

    def read_paths(self) -> list[str]:
        """Include optional files so absence is visible as a per-file error."""
        secret_paths = (TARGETS[C.WRITE_AUTH_KEYS] + TARGETS[C.WRITE_MILENAGE_CONSTANTS]
                        + TARGETS[C.WRITE_SQN_CONFIG]) if self.sysmo else []
        # Use physical model paths once; the planners accept these locations.
        from ..catalog import canonical
        return list(dict.fromkeys([*STANDARD_PATHS, *(canonical(p) for p in secret_paths)]))

    def capabilities(self, session: BaseSession) -> list[CapabilityState]:
        """Report honest availability; unknown access rules never authorize generic writes."""
        result = []
        for cap in C:
            available, reason, needs_adm = False, 'Not supported by this profile.', True
            if cap in (C.AUTHENTICATE, C.PIN_MANAGEMENT):
                available = cap == C.PIN_MANAGEMENT or 'ADF.USIM' in session.info.applications
                reason, needs_adm = ('' if available else 'USIM application absent.'), False
            elif cap == C.CREATE_FILES:
                reason = 'CREATE is not exposed by this engine.'
            elif cap in (C.DF_5GS, C.TUAK):
                available = session.info.has_df_5gs if cap == C.DF_5GS else self.id == 'sysmo-sja5'
                reason = '' if available else 'Not present on this card.'
                needs_adm = cap == C.TUAK
            elif cap == C.SELECT_ALGORITHM:
                available = self.sysmo
                reason = '' if available else 'Proprietary algorithm configuration is unknown.'
            elif cap in TARGETS:
                rule = 'UNKNOWN'
                for path in TARGETS[cap]:
                    meta = session.file_info(path)
                    if meta is None:
                        continue
                    rule = update_rule(meta.access)
                    if rule in ('ALW', 'ALWAYS', 'ADM1', 'ADM', 'PIN1', 'PIN2', 'UPIN') or (self.id != 'generic' and cap != C.WRITE_ICCID and rule == 'UNKNOWN'):
                        available = True
                        needs_adm = rule not in ('ALW', 'ALWAYS', 'PIN1', 'PIN2', 'UPIN')
                        break
                reason = ('Profile-supported; ARR update rule unreadable.' if available and rule == 'UNKNOWN'
                          else f'{rule} verification required.' if available and rule in ('PIN1', 'PIN2', 'UPIN')
                          else '' if available else 'File absent, update denied, or ARR update rule unreadable.')
            if cap in (C.WRITE_AUTH_KEYS, C.SELECT_ALGORITHM, C.WRITE_MILENAGE_CONSTANTS, C.WRITE_SQN_CONFIG) and not self.sysmo:
                available, reason = False, 'Proprietary authentication layout is unknown.'
            if self.id == 'eastcompeace' and cap == C.WRITE_AUTH_KEYS:
                available, reason = False, 'unknown — probe read-only'
            if self.id == 'sysmo-sja2' and cap in (C.DF_5GS, C.WRITE_SUCI, C.CREATE_FILES):
                available, reason = False, 'DF.5GS absent; ADF.USIM allows no admin CREATE (6982).'
            result.append(CapabilityState(cap, available, reason, needs_adm))
        return result
