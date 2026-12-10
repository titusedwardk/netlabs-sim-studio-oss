"""Service activation plans with bounded tables and file-presence warnings."""
from __future__ import annotations
from netlabs_sim_studio.api import Capability, ChangeSet, Snapshot
from netlabs_sim_studio.codecs import service_names, service_table_set
from ._common import USIM, ISIM, FIVEG, add, need, present


def plan_services(snap: Snapshot, table: str, enable: set[int], disable: set[int]) -> ChangeSet:
    """Plan UST/IST/EST edits without extending a short vendor service table."""
    table = table.upper()
    service_names(table)
    path = (ISIM if table == 'IST' else USIM)+'EF.'+table
    value = need(snap,path)
    raw = service_table_set(value.raw,enable,disable)
    plan = ChangeSet(f'Update {table} services')
    add(plan,snap,path,raw,Capability.WRITE_SERVICES,f'Enable {sorted(enable)}; disable {sorted(disable)}',text=f'{table}: {raw}')
    if table == 'UST':
        active = {i for i in (122,123,124,125) if len(raw)*4 >= i and int(raw[(i-1)//8*2:(i-1)//8*2+2],16) & (1<<((i-1)%8))}
        has_5gs = any(path.startswith(FIVEG) and present(snap,path) for path in snap.files)
        if active and not has_5gs:
            plan.warnings.append(f'UST {sorted(active)} enabled but DF.5GS files are absent; these services must remain off on SJA2 and Eastcompeace.')
        if 124 in active and not present(snap,FIVEG+'EF.SUCI_Calc_Info'):
            plan.warnings.append('UST 124 enabled but EF.SUCI_Calc_Info absent.')
        if 125 in active and 124 not in active:
            plan.warnings.append('UST 125 (SUCI calculation by USIM) requires UST 124 (subscription identifier privacy).')
    return plan
