"""ICCID-matched batch planning; application remains under the global review UI."""
from __future__ import annotations

import csv
import importlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from netlabs_sim_studio.api import AdmFormat, ApplyResult, CardSecrets, ChangeSet, Snapshot, StudioError, Vault
from netlabs_sim_studio.vault import atomic_write


@dataclass(frozen=True)
class BatchRow:
    """One card's requested values. Authentication values are never represented."""

    iccid: str
    imsi: str | None = None
    msisdn: str | None = None
    spn: str | None = None
    mcc: str | None = None
    mnc: str | None = None
    algorithm: str | None = None
    ki: str | None = field(default=None, repr=False)
    opc: str | None = field(default=None, repr=False)
    adm1: str | None = field(default=None, repr=False)
    adm_format: AdmFormat | None = None
    vault_ref: str | None = None


def read_csv(path: str | Path) -> list[BatchRow]:
    """Read a batch CSV, preserving leading zeroes and rejecting ambiguity."""
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise StudioError("The batch CSV needs a header row.")
        aliases = {"k": "ki", "key": "ki", "adm": "adm1", "vault": "vault_ref", "algo": "algorithm"}
        names = [aliases.get(name.strip().lower(), name.strip().lower()) for name in reader.fieldnames]
        allowed = set(BatchRow.__dataclass_fields__) | {"plmn"}
        if "iccid" not in names or len(set(names)) != len(names) or set(names) - allowed:
            raise StudioError("The batch header needs ICCID and unique supported columns.")
        rows = []
        for number, values in enumerate(reader, 2):
            if None in values or any(v is None for v in values.values()):
                raise StudioError(f"Batch row {number} has the wrong number of columns.")
            item = {name: values[original].strip() or None for original, name in zip(reader.fieldnames, names, strict=False)}
            plmn = item.pop("plmn", None)
            if plmn:
                match = re.fullmatch(r"([0-9]{3})[/ -]?([0-9]{2,3})", plmn)
                if not match or item.get("mcc") or item.get("mnc"):
                    raise StudioError(f"Batch row {number}: use PLMN or MCC/MNC, with 5 or 6 digits.")
                item.update(mcc=match[1], mnc=match[2])
            for name, pattern in (("iccid", r"[0-9]{18,22}"), ("imsi", r"[0-9]{5,15}"),
                                  ("msisdn", r"[0-9]{1,15}"), ("mcc", r"[0-9]{3}"), ("mnc", r"[0-9]{2,3}"),
                                  ("ki", r"[0-9a-fA-F]{32}"), ("opc", r"[0-9a-fA-F]{32}"),
                                  ("vault_ref", r"[0-9]{18,22}")):
                if (name == "iccid" or item.get(name)) and not re.fullmatch(pattern, item.get(name) or ""):
                    raise StudioError(f"Batch row {number}: {name} has an invalid format.")
            if bool(item.get("mcc")) != bool(item.get("mnc")):
                raise StudioError(f"Batch row {number}: supply both MCC and MNC.")
            try:
                if item.get("adm_format"):
                    item["adm_format"] = AdmFormat(item["adm_format"])
            except ValueError:
                raise StudioError(f"Batch row {number}: choose an explicit ADM format.") from None
            if item.get("adm1") and not item.get("adm_format"):
                raise StudioError(f"Batch row {number}: an ADM value needs an explicit ADM format.")
            rows.append(BatchRow(**item))
    if not rows:
        raise StudioError("The batch CSV contains no cards.")
    if len({row.iccid for row in rows}) != len(rows):
        raise StudioError("The batch CSV contains duplicate ICCIDs.")
    return rows


def resolve_secrets(row: BatchRow, vault: Vault | None = None) -> CardSecrets:
    """Resolve an explicit vault reference, with CSV fields taking precedence."""
    entry = None
    if row.vault_ref:
        entry = vault.get(row.vault_ref) if vault is not None else None
        if entry is None:
            raise StudioError("The batch vault reference is unavailable. Enable and unlock the vault first.")
    return CardSecrets(row.iccid, imsi=row.imsi or (entry.imsi if entry else None),
                       ki=row.ki or (entry.ki if entry else None), opc=row.opc or (entry.opc if entry else None),
                       algorithm=row.algorithm or (entry.algorithm if entry else None),
                       adm1=row.adm1 or (entry.adm1 if entry else None),
                       adm_format=row.adm_format or (entry.adm_format if entry else None))


def build_plan(snapshot: Snapshot, row: BatchRow, vault: Vault | None = None) -> ChangeSet:
    """Lazily combine the shared pure planners for the matching physical card."""
    if snapshot.iccid != row.iccid:
        raise StudioError("The inserted card ICCID does not match the current batch row.")
    secrets = resolve_secrets(row, vault)
    plan = ChangeSet(f"Batch card {row.iccid}")
    if row.mcc and row.mnc:
        network = importlib.import_module("netlabs_sim_studio.plans.network")
        # A vault's original IMSI must not override the preset's new PLMN
        # derivation. Only an explicit desired CSV IMSI overrides that preset.
        plan.extend(network.plan_test_plmn(snapshot, mcc=row.mcc, mnc=row.mnc, imsi=row.imsi, spn=row.spn))
    elif secrets.imsi is not None or row.spn is not None:
        identity = importlib.import_module("netlabs_sim_studio.plans.identity")
        plan.extend(identity.plan_identity(snapshot, imsi=secrets.imsi, spn=row.spn))
    if row.msisdn is not None:
        identity = importlib.import_module("netlabs_sim_studio.plans.identity")
        plan.extend(identity.plan_identity(snapshot, msisdn=row.msisdn))
    if secrets.ki or secrets.opc or secrets.algorithm:
        if not secrets.ki or not secrets.opc:
            raise StudioError("Batch authentication programming needs both K and OPc.")
        auth = importlib.import_module("netlabs_sim_studio.plans.auth")
        plan.extend(auth.plan_auth(snapshot, snapshot.profile_id, algorithm=secrets.algorithm or "milenage",
                                   k=secrets.ki, opc=secrets.opc))
    return plan


@dataclass
class BatchResult:
    """Exportable progress containing no secret values or arbitrary error text."""

    iccid: str
    imsi: str
    status: str
    core_status: str = "not requested"


class BatchRun:
    """Step-through state machine that advances only after the queued plan verifies."""

    def __init__(self, rows: list[BatchRow]) -> None:
        if not rows or len({row.iccid for row in rows}) != len(rows):
            raise StudioError("A batch needs at least one card and unique ICCIDs.")
        self.rows = list(rows)
        self.index = 0
        self.pending: ChangeSet | None = None
        self._pending_imsi = ""
        self.results: list[BatchResult] = []

    @property
    def current(self) -> BatchRow | None:
        """The next card to review, or None after every row is resolved."""
        return self.rows[self.index] if self.index < len(self.rows) else None

    def prepare(self, snapshot: Snapshot, vault: Vault | None = None) -> ChangeSet:
        """Build a plan once; the caller passes it to AppContext.queue for review."""
        if self.current is None:
            raise StudioError("This batch is complete.")
        if self.pending is not None:
            raise StudioError("Review and apply the pending card before preparing another plan.")
        plan = build_plan(snapshot, self.current, vault)
        if not plan:
            raise StudioError("This card has no changes to apply. Review the CSV or skip the row.")
        self._pending_imsi = _planned_imsi(snapshot, plan) or self.current.imsi or (
            "" if self.current.mcc else resolve_secrets(self.current, vault).imsi or "")
        self.pending = plan
        return plan

    def applied(self, result: ApplyResult, iccid: str | None) -> bool:
        """Accept only this card's complete, verified plan; return whether it advanced."""
        if self.pending is None or self.current is None or iccid != self.current.iccid:
            return False
        required = {(c.path, c.record, c.new_raw) for c in self.pending.changes}
        actual = {(c.path, c.record, c.new_raw) for c in result.applied}
        if not result.ok:
            self._record("failed; inspect before retry")
            return False
        if not result.verified or not required.issubset(actual):
            self._record("unverified")
            return False
        self._record("verified")
        self.index += 1
        self.pending = None
        self._pending_imsi = ""
        return True

    def _record(self, status: str) -> None:
        assert self.current is not None
        previous = next((row for row in self.results if row.iccid == self.current.iccid), None)
        if previous is None:
            self.results.append(BatchResult(self.current.iccid, self._pending_imsi or self.current.imsi or "", status))
        else:
            previous.status = status

    def skip(self) -> None:
        """Explicitly skip a row before anything has been queued."""
        if self.pending is not None or self.current is None:
            raise StudioError("A pending plan must be resolved before skipping a card.")
        self._record("skipped")
        self.index += 1

    def export_results(self, path: str | Path) -> Path:
        """Atomically write an allowlisted result CSV with all secrets omitted."""
        import io
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["iccid", "imsi", "status", "core_status"])
        completed = {row.iccid: row for row in self.results}
        for planned in self.rows:
            row = completed.get(planned.iccid)
            if row is None:
                status = "awaiting apply" if self.pending and self.current and planned.iccid == self.current.iccid else "not processed"
                row = BatchResult(planned.iccid, planned.imsi or "", status)
            writer.writerow([row.iccid, row.imsi, row.status, row.core_status])
        destination = Path(path)
        atomic_write(destination, stream.getvalue().encode())
        return destination


def _planned_imsi(snapshot: Snapshot, plan: ChangeSet) -> str:
    """Use the shared decoder for the actual planned identity, never guess it."""
    for change in plan.changes:
        if change.path.endswith("/EF.IMSI"):
            return importlib.import_module("netlabs_sim_studio.codecs").decode_imsi(change.new_raw)
    for path, value in snapshot.files.items():
        if path.endswith("/EF.IMSI"):
            if isinstance(value.decoded, str):
                return value.decoded
            if isinstance(value.decoded, dict) and isinstance(value.decoded.get("imsi"), str):
                return value.decoded["imsi"]
    return ""
