"""ISIM identity and proxy-server plans."""
from __future__ import annotations
from collections.abc import Sequence
from netlabs_sim_studio.api import Capability, ChangeSet, Snapshot
from netlabs_sim_studio import codecs as c
from ._common import ISIM, add, need


def plan_isim(snap: Snapshot, *, impi: str | None = None,
              impus: Sequence[str] | None = None, domain: str | None = None,
              pcscf: str | Sequence[str] | None = None) -> ChangeSet:
    """Update ISIM TLVs; supplied record lists replace and clear unused records."""
    plan = ChangeSet('Update IMS identities and P-CSCF')
    for kind,field,value in [('impi','IMPI',impi),('domain','DOMAIN',domain)]:
        if value is not None:
            old = need(snap,ISIM+'EF.'+field)
            add(plan,snap,old.path,c.encode_isim(kind,value,len(old.raw)//2),Capability.ISIM,f'Update {field}',text=value,decode=lambda raw,k=kind:c.decode_isim(k,raw))
    for kind,field,values in [('impu','IMPU',impus),('pcscf','P-CSCF',pcscf)]:
        if values is None:
            continue
        if isinstance(values,str):
            values = [values]
        values = list(values)
        path = ISIM+'EF.'+field
        if field == 'P-CSCF' and snap.get(path) is None:
            path = ISIM+'EF.PCSCF'
        old = need(snap,path)
        records = old.records or []
        if len(values) > len(records):
            raise ValueError(f'EF.{field} has only {len(records)} records.')
        for index,raw in enumerate(records):
            text = values[index] if index < len(values) else ''
            new = c.encode_isim(kind,text,len(raw)//2) if text else 'ff'*(len(raw)//2)
            add(plan,snap,old.path,new,Capability.ISIM,f'Update {field} record {index+1}',record=index+1,text=text,decode=lambda raw,k=kind:c.decode_isim(k,raw) if not raw.startswith('ff') else '')
    return plan
