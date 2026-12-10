"""Eastcompeace output-file importer (synthetic-layout validated).

The supported layout has a K4 = <32 hex> header followed by CSV, tab-separated,
or whitespace-separated card rows. Mapping overrides are canonical -> column.
Ki and OPc are exactly one AES-128-ECB block each, without padding.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Mapping

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from netlabs_sim_studio.api import AdmFormat, CardSecrets
from .csv_import import VendorImportError, mapped_rows, secrets_from_row


def parse_output_file(path: str | Path, field_mapping: Mapping[str, str] | None = None) -> list[CardSecrets]:
    """Decrypt vendor Ki/OPc using the K4 header; never include values in errors."""
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    k4 = None
    start = None
    for i, line in enumerate(lines):
        match = re.fullmatch(r"\s*[#;]?\s*K4\s*[:=]\s*([0-9a-fA-F]{32})\s*", line, re.I)
        if match:
            if k4 is not None:
                raise VendorImportError("The vendor file contains more than one K4 header.")
            k4 = bytes.fromhex(match[1])
        if re.search(r"\bICCID\b", line, re.I) or (field_mapping and field_mapping.get("iccid", "\0") in line):
            start = i
            break
    if k4 is None or start is None:
        raise VendorImportError("Expected a K4 header followed by a card table containing ICCID.")
    table = "\n".join(lines[start:])
    if not any(delimiter in lines[start] for delimiter in (",", ";", "\t", "|")):
        table = "\n".join(",".join(line.split()) for line in lines[start:] if line.strip())
    rows = mapped_rows(table, field_mapping)
    entries = []
    for number, row in enumerate(rows, start + 2):
        for field in ("ki", "opc"):
            encrypted = row.get(field, "")
            if not re.fullmatch(r"[0-9a-fA-F]{32}", encrypted):
                raise VendorImportError(f"Row {number}: encrypted {field} must be one 16-byte AES block.")
            decryptor = Cipher(algorithms.AES(k4), modes.ECB()).decryptor()
            row[field] = (decryptor.update(bytes.fromhex(encrypted)) + decryptor.finalize()).hex()
        row.setdefault("adm_format", AdmFormat.ASCII_UPPER.value)
        entries.append(secrets_from_row(row, number))
    if len({entry.iccid for entry in entries}) != len(entries):
        raise VendorImportError("The vendor file contains duplicate ICCIDs.")
    return entries
