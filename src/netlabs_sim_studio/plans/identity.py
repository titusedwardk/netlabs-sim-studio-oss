"""Plans for subscriber identity, displayed name and access classes."""
from __future__ import annotations
from collections.abc import Iterable

from netlabs_sim_studio.api import Capability as C, ChangeSet, Snapshot
from netlabs_sim_studio import codecs as c
from ._common import USIM, add, need, present, location_warnings


def plan_identity(snap: Snapshot, *, imsi: str | None = None, msisdn: str | None = None,
                  spn: str | None = None, spn_display: int | None = None,
                  acc: int | Iterable[int] | None = None,
                  mnc_length: int | None = None, iccid: str | None = None) -> ChangeSet:
    """Build identity edits; all lengths and previous bytes come from the snapshot."""
    plan = ChangeSet('Update subscriber identity')
    if imsi is not None:
        add(plan, snap, USIM+'EF.IMSI', c.encode_imsi(imsi), C.WRITE_IMSI,
            'Update IMSI', text=imsi, decode=c.decode_imsi)
        ad = present(snap, USIM+'EF.AD')
        mlen = mnc_length if mnc_length is not None else c.decode_ad(ad.raw) if ad and ad.raw else None
        hplmn = present(snap, USIM+'EF.HPLMNwAcT')
        if hplmn and hplmn.raw:
            home = c.decode_plmn(hplmn.raw[:6])
            if home and (not imsi.startswith(''.join(home)) or (mlen and mlen != len(home[1]))):
                plan.warnings.append('The new IMSI MCC/MNC differs from HPLMN; review home-network lists and EF.AD.')
    if msisdn is not None:
        value = need(snap, USIM+'EF.MSISDN')
        if not value.records:
            raise ValueError('EF.MSISDN requires readable records.')
        previous = c.decode_msisdn(value.records[0])
        raw = c.encode_msisdn(msisdn, alpha_id=previous.get('alpha_id',''), length=len(value.records[0])//2)
        add(plan, snap, value.path, raw, C.WRITE_MSISDN, 'Update MSISDN', record=1, text=msisdn, decode=c.decode_msisdn)
    if spn is not None or spn_display is not None:
        value = need(snap, USIM+'EF.SPN')
        previous = c.decode_spn(value.raw)
        name = previous['spn'] if spn is None else spn
        display = previous['display_cond'] & 3 if spn_display is None else spn_display
        add(plan, snap, value.path, c.encode_spn(name,display,len(value.raw)//2), C.WRITE_SPN,
            'Update service provider name and display condition', text=f'{name} (display {display})', decode=c.decode_spn)
    if acc is not None:
        add(plan, snap, USIM+'EF.ACC', c.encode_acc(acc), C.WRITE_ACC, 'Update access classes', decode=c.decode_acc)
    if mnc_length is not None:
        value = need(snap, USIM+'EF.AD')
        add(plan, snap, value.path, c.encode_ad(mnc_length,value.raw), C.WRITE_AD,
            'Update EF.AD MNC length', text=str(mnc_length), decode=c.decode_ad)
        if imsi is None:
            plan.warnings.append('Changing EF.AD changes how the IMSI is split into MCC, MNC and MSIN; review the IMSI.')
    if iccid is not None:
        from pySim.utils import enc_iccid, dec_iccid
        # ICCID writes are an explicit capability, never inferred from identity edits.
        if not isinstance(iccid,str) or not iccid.isascii() or not iccid.isdigit() or not 18 <= len(iccid) <= 20:
            raise ValueError('ICCID must contain 18–20 decimal digits.')
        add(plan, snap, 'MF/EF.ICCID', enc_iccid(iccid), C.WRITE_ICCID, 'Update ICCID', text=iccid, decode=dec_iccid)
        plan.warnings.append('Changing ICCID changes the card identifier used by snapshots, vault records and batch matching.')
    location_warnings(snap, plan)
    return plan
