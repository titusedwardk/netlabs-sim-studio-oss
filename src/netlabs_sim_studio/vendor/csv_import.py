"""Generic CSV importer with explicit mapping overrides and column detection."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Mapping

from netlabs_sim_studio.api import AdmFormat, CardSecrets, StudioError


class VendorImportError(StudioError):
    """A vendor file has an unsupported layout or invalid field."""


ALIASES = {
    "iccid": ("iccid", "icc_id", "card_serial", "serial"),
    "imsi": ("imsi",), "ki": ("ki", "k", "key", "auth_key", "encrypted_ki", "eki"),
    "opc": ("opc", "op_c", "encrypted_opc", "eopc"), "op": ("op",),
    "adm1": ("adm1", "adm", "adm_1"), "pin1": ("pin1", "pin", "pin_1"),
    "puk1": ("puk1", "puk", "puk_1"), "pin2": ("pin2", "pin_2"), "puk2": ("puk2", "puk_2"),
    "algorithm": ("algorithm", "algo"), "adm_format": ("adm_format",), "note": ("note", "notes"),
    "kic": ("kic", "ki_c"), "kid": ("kid", "ki_d"), "kik": ("kik", "ki_k"),
}


def _normal(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def mapped_rows(text: str, field_mapping: Mapping[str, str] | None = None) -> list[dict[str, str]]:
    """Map canonical field names to detected or explicitly named CSV columns."""
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text, newline=""), dialect=dialect)
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise VendorImportError("The vendor file needs a unique header row.")
    columns = {_normal(name): name for name in reader.fieldnames}
    if len(columns) != len(reader.fieldnames):
        raise VendorImportError("The vendor header contains ambiguous column names.")
    mapping = {}
    for canonical, aliases in ALIASES.items():
        matches = [columns[_normal(alias)] for alias in aliases if _normal(alias) in columns]
        matches = list(dict.fromkeys(matches))
        if len(matches) > 1 and canonical not in (field_mapping or {}):
            raise VendorImportError(f"More than one column matches {canonical}; provide a field mapping.")
        if matches:
            mapping[canonical] = matches[0]
    for canonical, column in (field_mapping or {}).items():
        if canonical not in ALIASES or column not in reader.fieldnames:
            raise VendorImportError("The field mapping names an unknown field or missing column.")
        mapping[canonical] = column
    if "iccid" not in mapping:
        raise VendorImportError("No ICCID column was found in the vendor file.")
    result = []
    for number, row in enumerate(reader, 2):
        if None in row or any(value is None for value in row.values()):
            raise VendorImportError(f"Row {number} has the wrong number of columns.")
        result.append({field: row[column].strip() for field, column in mapping.items()})
    return result


def secrets_from_row(row: dict[str, str], number: int) -> CardSecrets:
    """Validate one mapped row, reporting field names without exposing values."""
    iccid = row.get("iccid", "")
    if not iccid.isascii() or not iccid.isdigit() or not 18 <= len(iccid) <= 22:
        raise VendorImportError(f"Row {number}: ICCID must contain 18–22 digits.")
    for field in ("ki", "opc", "op", "kic", "kid", "kik"):
        value = row.get(field, "")
        if value and not re.fullmatch(r"[0-9a-fA-F]{32}", value):
            raise VendorImportError(f"Row {number}: {field} must contain 32 hexadecimal digits.")
    if row.get("imsi") and not re.fullmatch(r"[0-9]{5,15}", row["imsi"]):
        raise VendorImportError(f"Row {number}: IMSI must contain 5–15 digits.")
    try:
        adm_format = AdmFormat(row["adm_format"]) if row.get("adm_format") else None
    except ValueError as exc:
        raise VendorImportError(f"Row {number}: ADM format must be hex, ascii or ascii-upper.") from exc
    values = {k: v or None for k, v in row.items() if k not in {"adm_format", "kic", "kid", "kik", "note"}}
    values.update(adm_format=adm_format, note=row.get("note", ""),
                  extra={k.upper(): row[k] for k in ("kic", "kid", "kik") if row.get(k)})
    return CardSecrets(**values)


def parse_csv(path: str | Path, field_mapping: Mapping[str, str] | None = None) -> list[CardSecrets]:
    """Read plaintext vendor CSV, rejecting duplicate ICCIDs and malformed keys."""
    rows = mapped_rows(Path(path).read_text(encoding="utf-8-sig"), field_mapping)
    entries = [secrets_from_row(row, n) for n, row in enumerate(rows, 2)]
    if len({entry.iccid for entry in entries}) != len(entries):
        raise VendorImportError("The vendor file contains duplicate ICCIDs.")
    return entries
