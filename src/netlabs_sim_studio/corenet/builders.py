"""Pure subscriber builders based on the lab provisioning scripts.

The shapes follow cloud/subscribers/provision.py and cloud/ims/provision-pyhss.py.
Open5GS session type 3 (IPv4v6) matches the live netLabs!UG subscribers (checked 14 Nov 2026).
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from netlabs_sim_studio.api import StudioError


@dataclass(frozen=True)
class Subscriber:
    """Validated inputs shared by Open5GS, PyHSS and OAI exporters."""

    imsi: str
    k: str = field(repr=False)
    opc: str = field(repr=False)
    msisdn: str = ""
    amf: str = "8000"
    sqn: int = 0
    sst: int = 1
    sd: str = "000001"
    dnn: str = "internet"
    ims: bool = True
    mcc: str = "001"
    mnc: str = "01"

    def __post_init__(self) -> None:
        for name, pattern in (("imsi", r"[0-9]{5,15}"), ("k", r"[0-9a-fA-F]{32}"),
                              ("opc", r"[0-9a-fA-F]{32}"), ("amf", r"[0-9a-fA-F]{4}"),
                              ("sd", r"[0-9a-fA-F]{6}"), ("mcc", r"[0-9]{3}"),
                              ("mnc", r"[0-9]{2,3}"), ("dnn", r"[A-Za-z0-9][A-Za-z0-9.-]{0,99}")):
            if not re.fullmatch(pattern, getattr(self, name)):
                raise StudioError(f"The subscriber {name} has an invalid format.")
        if self.msisdn and not re.fullmatch(r"[0-9]{1,15}", self.msisdn):
            raise StudioError("MSISDN must contain at most 15 digits.")
        if type(self.sst) is not int or type(self.sqn) is not int or not 1 <= self.sst <= 255 or not 0 <= self.sqn < 2**48:
            raise StudioError("SST must be 1–255 and SQN must fit in 48 bits.")
        if self.ims and self.dnn == "ims":
            raise StudioError("Use a data DNN distinct from ims when IMS is enabled.")

    @property
    def ims_domain(self) -> str:
        """3GPP IMS domain with a three-digit MNC."""
        return f"ims.mnc{self.mnc.zfill(3)}.mcc{self.mcc}.3gppnetwork.org"


def _rate(value: int = 1_000_000_000, unit: int = 0) -> dict[str, Any]:
    return {"downlink": {"value": value, "unit": unit}, "uplink": {"value": value, "unit": unit}}


def _arp(priority: int, cap: int = 1, vulnerability: int = 2) -> dict[str, int]:
    return {"priority_level": priority, "pre_emption_capability": cap, "pre_emption_vulnerability": vulnerability}


def _pcc(qi: int, priority: int, vulnerability: int, gbr: int, mbr: int) -> dict[str, Any]:
    return {"qos": {"index": qi, "arp": _arp(priority, 2, vulnerability),
                    "gbr": _rate(gbr, 1), "mbr": _rate(mbr, 1)}, "flow": []}


def build_open5gs(subscriber: Subscriber) -> dict[str, Any]:
    """Build a complete Open5GS schema-v1 subscriber document (IPv4v6 sessions, as on the live core)."""
    s = subscriber
    sessions = [{"name": s.dnn, "type": 3, "qos": {"index": 9, "arp": _arp(8)}, "ambr": _rate(), "pcc_rule": []}]
    if s.ims:
        sessions.append({"name": "ims", "type": 3, "qos": {"index": 5, "arp": _arp(1)}, "ambr": _rate(),
                         "pcc_rule": [_pcc(1, 2, 1, 128, 128), _pcc(2, 4, 2, 1024, 2048)]})
    return {"schema_version": 1, "imsi": s.imsi, "msisdn": [s.msisdn] if s.msisdn else [],
            "security": {"k": s.k.lower(), "opc": s.opc.lower(), "op": None, "amf": s.amf.lower(), "sqn": s.sqn},
            "ambr": _rate(), "slice": [{"sst": s.sst, "sd": s.sd.lower(), "default_indicator": True, "session": sessions}],
            "mme_host": [], "mm_realm": [], "purge_flag": [], "access_restriction_data": 32,
            "subscriber_status": 0, "network_access_mode": 0, "operator_determined_barring": 0,
            "subscribed_rau_tau_timer": 12, "__v": 0}


def build_pyhss(subscriber: Subscriber, *, auc_id: int | None = None,
                internet_id: int | None = None, ims_id: int | None = None) -> dict[str, dict[str, Any]]:
    """Build AUC, subscriber and IMS records; resolve foreign IDs at push time."""
    s = subscriber
    if not s.msisdn:
        raise StudioError("PyHSS provisioning needs an MSISDN.")
    peer = f"scscf.{s.ims_domain}"
    return {"auc": {"imsi": s.imsi, "ki": s.k.lower(), "opc": s.opc.lower(), "amf": s.amf.lower(), "sqn": s.sqn},
            "subscriber": {"imsi": s.imsi, "enabled": True, "auc_id": auc_id, "default_apn": internet_id,
                           "apn_list": f"{internet_id},{ims_id}" if internet_id is not None and ims_id is not None else None,
                           "msisdn": s.msisdn, "ue_ambr_dl": 0, "ue_ambr_ul": 0},
            "ims_subscriber": {"imsi": s.imsi, "msisdn": s.msisdn, "msisdn_list": f"[{s.msisdn}]",
                               "sh_profile": "string", "ifc_path": "default_ifc.xml", "scscf_peer": peer,
                               "scscf": f"sip:{peer}:6060", "scscf_realm": s.ims_domain}}


def build_oai_uicc(subscriber: Subscriber, *, masked: bool = False) -> str:
    """Return an nrUE uicc0 block; explicit unmasked export is for clipboard only."""
    s = subscriber
    k, opc = ("**", "**") if masked else (s.k.lower(), s.opc.lower())
    return (f'uicc0 = {{\n  imsi = "{s.imsi}";\n  key = "{k}";\n  opc = "{opc}";\n'
            f'  dnn = "{s.dnn}";\n  nssai_sst = {s.sst};\n  nssai_sd = 0x{s.sd};\n}};\n')


SECRET_FIELDS = frozenset({"k", "ki", "key", "opc", "op", "adm", "adm1", "pin1", "pin2", "puk1", "puk2", "kic", "kid", "kik"})


def mask(value: Any) -> Any:
    """Return a recursive copy with all known secret fields masked."""
    if isinstance(value, dict):
        return {k: "**" if k.casefold() in SECRET_FIELDS and v is not None else mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v) for v in value]
    return copy.deepcopy(value)
