"""DF.5GS SUCI configuration plans."""
from __future__ import annotations
from collections.abc import Iterable, Mapping
from typing import Any
from netlabs_sim_studio.api import Capability, ChangeSet, Snapshot
from netlabs_sim_studio import codecs as c
from ._common import FIVEG, add, need
from .services import plan_services


def plan_suci(snap: Snapshot, *, protection_schemes: Iterable[Mapping[str,Any]],
              hn_keys: Iterable[Mapping[str,Any]], routing_indicator: str | None = None,
              suci_by_usim: bool = False) -> ChangeSet:
    """Plan public SUCI data and UST 124/125 consistently; no private key is stored."""
    protection_schemes = list(protection_schemes)
    hn_keys = list(hn_keys)
    if not protection_schemes:
        raise ValueError('At least one SUCI protection scheme is required before enabling privacy services.')
    value = need(snap,FIVEG+'EF.SUCI_Calc_Info')
    plan = ChangeSet('Configure SUCI subscriber privacy')
    raw = c.encode_suci_calc_info(protection_schemes,hn_keys,len(value.raw)//2)
    add(plan,snap,value.path,raw,Capability.WRITE_SUCI,'Update SUCI protection schemes and home-network public keys',text='Public SUCI configuration',decode=c.decode_suci_calc_info)
    if routing_indicator is not None:
        routing = need(snap,FIVEG+'EF.Routing_Indicator')
        add(plan,snap,routing.path,c.encode_routing_indicator(routing_indicator,routing.raw),Capability.WRITE_SUCI,'Update routing indicator',text=routing_indicator,decode=c.decode_routing_indicator)
    plan.extend(plan_services(snap,'UST',{124,125} if suci_by_usim else {124},set() if suci_by_usim else {125}))
    if any(x['identifier'] == 0 for x in protection_schemes):
        plan.warnings.append('The null protection scheme exposes the subscriber identity when selected.')
    return plan
