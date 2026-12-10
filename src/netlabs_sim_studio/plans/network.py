"""Network selection and location reset plans."""
from __future__ import annotations
from collections.abc import Sequence
from netlabs_sim_studio.api import Capability as C, ChangeSet, PlmnEntry, Snapshot
from netlabs_sim_studio import codecs as c
from ._common import USIM, FIVEG, add, need, present, location_warnings
from .identity import plan_identity


def _warn_network(snap: Snapshot, plan: ChangeSet, mcc: str, mnc: str) -> None:
    forbidden = present(snap,USIM+'EF.FPLMN')
    if forbidden and forbidden.raw:
        values = [c.decode_plmn(forbidden.raw[i:i+6]) for i in range(0,len(forbidden.raw),6)]
        if (mcc,mnc) in values:
            plan.warnings.append('EF.FPLMN contains the new PLMN; clear the forbidden list before registration.')
    ad = present(snap,USIM+'EF.AD')
    if ad and ad.raw and c.decode_ad(ad.raw) != len(mnc):
        plan.warnings.append('The MNC length in EF.AD disagrees with the new MNC; the plan includes an EF.AD correction.')
        correction = plan_identity(snap,mnc_length=len(mnc))
        for change in correction.changes:
            previous = next((x for x in plan.changes if x.path == change.path and x.record == change.record),None)
            if previous is not None and previous.new_raw != change.new_raw:
                raise ValueError('Requested home PLMNs disagree on the MNC length.')
            if previous is None:
                plan.changes.append(change)


def plan_reset_loci(snap: Snapshot, *, mcc: str, mnc: str) -> ChangeSet:
    """Reset all readable location files, including optional DF.5GS location."""
    c.encode_plmn(mcc,mnc)
    plan = ChangeSet('Reset registration and location information')
    for name,kind in [('LOCI','loci'),('PSLOCI','psloci'),('EPSLOCI','eps'),('5GS3GPPLOCI','5gs')]:
        path = (FIVEG if kind == '5gs' else USIM)+'EF.'+name
        value = present(snap,path)
        if value and value.raw:
            add(plan,snap,path,c.encode_loci_reset(kind,mcc,mnc,len(value.raw)//2),C.RESET_LOCI,
                f'Reset {name} to not updated',text=f'{mcc}/{mnc}: not updated')
    if not plan.changes and not any(present(snap,p+'EF.'+n) for p,n in [(USIM,'LOCI'),(USIM,'PSLOCI'),(USIM,'EPSLOCI'),(FIVEG,'5GS3GPPLOCI')]):
        plan.warnings.append('No readable location files are present in the snapshot.')
    return plan


def plan_plmn_lists(snap: Snapshot, *, hplmn: Sequence[PlmnEntry] | None = None,
                    oplmn: Sequence[PlmnEntry] | None = None,
                    plmn: Sequence[PlmnEntry] | None = None,
                    ehplmn: Sequence[tuple[str,str]] | None = None,
                    clear_fplmn: bool = False) -> ChangeSet:
    """Replace entire requested lists, retaining file sizes and FF padding."""
    plan = ChangeSet('Update network selection lists')
    for name, entries in [('HPLMNwAcT',hplmn),('OPLMNwAcT',oplmn),('PLMNwAcT',plmn)]:
        if entries is not None:
            value = need(snap,USIM+'EF.'+name)
            if value.raw is None or len(value.raw) % 10:
                raise ValueError(f'{name} length is not a whole number of five-byte entries.')
            entries = list(entries)
            raw = c.pad_file(''.join(c.encode_plmn_act(e) for e in entries),len(value.raw)//2)
            add(plan,snap,value.path,raw,C.WRITE_PLMN_LISTS,f'Replace {name}',text=str(entries))
            if name == 'HPLMNwAcT' and entries:
                _warn_network(snap,plan,entries[0].mcc,entries[0].mnc)
                identity = present(snap,USIM+'EF.IMSI')
                if identity and identity.raw and not c.decode_imsi(identity.raw).startswith(entries[0].mcc+entries[0].mnc):
                    plan.warnings.append('The IMSI MCC/MNC differs from the new HPLMN.')
    if ehplmn is not None:
        value = need(snap,USIM+'EF.EHPLMN')
        raw = c.pad_file(''.join(c.encode_plmn(*x) for x in ehplmn),len(value.raw)//2)
        add(plan,snap,value.path,raw,C.WRITE_EHPLMN,'Replace equivalent home PLMNs',text=str(ehplmn))
    if clear_fplmn:
        value = need(snap,USIM+'EF.FPLMN')
        add(plan,snap,value.path,'ff'*(len(value.raw)//2),C.WRITE_PLMN_LISTS,'Clear forbidden PLMNs',text='Empty')
        plan.warnings[:] = [w for w in plan.warnings if not w.startswith('EF.FPLMN contains')]
    location_warnings(snap,plan)
    return plan


def plan_test_plmn(snap: Snapshot, *, mcc: str, mnc: str, imsi: str | None = None,
                   spn: str | None = None) -> ChangeSet:
    """Reproduce the testbed preset, preserving bytes after each first PLMN entry.

    Optional identity/name arguments mean leave that field unchanged. EF.AD is
    also corrected when necessary; optional 5GS location is reset when present.
    """
    c.encode_plmn(mcc,mnc)
    plan = ChangeSet(f'Move subscriber to test PLMN {mcc}/{mnc}')
    identity = plan_identity(snap,imsi=imsi,spn=spn,spn_display=0 if spn is not None else None)
    if imsi is not None and imsi.startswith(mcc+mnc):
        identity.warnings[:] = [w for w in identity.warnings if not w.startswith('The new IMSI MCC/MNC differs from HPLMN')]
    plan.extend(identity)
    entry = PlmnEntry(mcc,mnc,frozenset({'utran','eutran','ngran','gsm','gsm-compact'}))
    for name in ('HPLMNwAcT','OPLMNwAcT','PLMNwAcT'):
        value = present(snap,USIM+'EF.'+name)
        if value and value.raw:
            if len(value.raw) < 10 or len(value.raw) % 10:
                raise ValueError(f'{name} does not contain complete PLMNwAcT entries.')
            add(plan,snap,value.path,c.encode_plmn_act(entry)+value.raw[10:],C.WRITE_PLMN_LISTS,
                f'Set the first {name} entry',text=f'{mcc}/{mnc} (AcT c8c0), remaining entries preserved')
        else:
            plan.warnings.append(f'EF.{name} is absent or unreadable; its first entry cannot be updated.')
    _warn_network(snap,plan,mcc,mnc)
    plan.extend(plan_reset_loci(snap,mcc=mcc,mnc=mnc))
    # Reject states reset above do not remain a risk after this plan is applied.
    plan.warnings[:] = list(dict.fromkeys(w for w in plan.warnings if 'still contains a location reject' not in w))
    location_warnings(snap,plan)
    current_identity = present(snap,USIM+'EF.IMSI')
    effective_imsi = imsi
    if effective_imsi is None and current_identity and current_identity.raw:
        effective_imsi = c.decode_imsi(current_identity.raw)
    if effective_imsi is not None and not effective_imsi.startswith(mcc+mnc):
        plan.warnings.append('The IMSI MCC/MNC differs from the requested test PLMN.')
    return plan
