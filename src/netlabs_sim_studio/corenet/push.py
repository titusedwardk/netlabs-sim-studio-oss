"""SSH provisioning with masked previews, read-before-write and safe errors.

No subprocess runs at import time. A dry run never opens SSH. The runner is
injectable so tests cannot accidentally touch a core.
"""
from __future__ import annotations

import json
import copy
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from netlabs_sim_studio.api import ConfirmationRequired, StudioError
from .builders import SECRET_FIELDS, mask
from .targets import Target

Runner = Callable[..., subprocess.CompletedProcess[str]]
_PREFIX = "NETLABS_JSON:"
_UNSPECIFIED = object()


@dataclass(frozen=True)
class FieldDiff:
    """One managed field that will change, with secret values always masked."""

    path: str
    old: Any
    new: Any


@dataclass(frozen=True)
class PushPreview:
    """Safe-to-display command, stdin and managed-field differences."""

    target: str
    command: tuple[str, ...]
    stdin: str
    differences: tuple[FieldDiff, ...]
    existing_known: bool

    @property
    def command_text(self) -> str:
        return shlex.join(self.command)


@dataclass(frozen=True)
class PushResult:
    """Outcome reported by the core, without credentials or subscriber records."""

    target: str
    imsi: str
    outcome: str
    records: dict[str, str] = field(default_factory=dict)


def _flatten(value: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    result = {}
    for name, item in value.items():
        key = f"{prefix}.{name}" if prefix else name
        if isinstance(item, dict) and item:
            result.update(_flatten(item, key))
        else:
            result[key] = item
    return result


def diff_documents(existing: dict[str, Any] | None, desired: dict[str, Any]) -> list[FieldDiff]:
    """Compare managed fields only; preserve live SQN and unrelated core fields."""
    before, after = _flatten(existing or {}), _flatten(desired)
    result = []
    for name, value in after.items():
        if existing is not None and name in {"security.sqn", "auc.sqn"}:
            continue
        if value is None and name in {"subscriber.auc_id", "subscriber.default_apn", "subscriber.apn_list"}:
            continue  # Resolved only after dependent records have been created.
        if name not in before or before[name] != value:
            secret = name.rsplit(".", 1)[-1].casefold() in SECRET_FIELDS
            result.append(FieldDiff(name, "**" if secret and before.get(name) is not None else mask(before.get(name)),
                                    "**" if secret and value is not None else mask(value)))
    return result


def _mongo_script(document: dict[str, Any], *, apply: bool, expected: Any = _UNSPECIFIED) -> str:
    payload = json.dumps(document, separators=(",", ":"))
    expected_json = json.dumps(expected if expected is not _UNSPECIFIED else None, separators=(",", ":"))
    return f'''const desired = {payload};
const existing = db.subscribers.findOne({{imsi: desired.imsi}});
const plain = x => x === undefined ? null : EJSON.serialize(x, {{relaxed: true}});
const out = x => print("{_PREFIX}" + JSON.stringify(x));
if (!{str(apply).lower()}) {{
  out({{existing: existing ? plain(existing) : null}});
}} else {{
  const fields = {{}};
  for (const [key, value] of Object.entries(desired)) {{
    if (key === "security") {{
      for (const [k, v] of Object.entries(value)) {{
        if (k !== "sqn") fields["security." + k] = v;
      }}
    }} else fields[key] = value;
  }}
  const stable = x => Array.isArray(x) ? x.map(stable) :
    x && typeof x === "object" ? Object.fromEntries(Object.keys(x).sort().map(k => [k, stable(x[k])])) : x;
  const equal = (a, b) => JSON.stringify(stable(plain(a))) === JSON.stringify(stable(plain(b)));
  const get = (x, path) => path.split(".").reduce((v, k) => v == null ? undefined : v[k], x);
  const expected = {expected_json};
  if ({str(expected is not _UNSPECIFIED).lower()} &&
      ((!existing !== !expected) || (existing && Object.keys(fields).some(k => !equal(get(existing, k), get(expected, k))))))
    throw new Error("Subscriber changed since preview; preview again");
  const changed = !existing || Object.entries(fields).some(([k, v]) => !equal(get(existing, k), v));
  if (!changed) out({{outcome: "unchanged", imsi: desired.imsi}});
  else {{
    const result = db.subscribers.updateOne({{imsi: desired.imsi}},
      {{$set: fields, $setOnInsert: {{"security.sqn": Long.fromString(String(desired.security.sqn))}}}}, {{upsert: true}});
    if (!result.acknowledged) throw new Error("Subscriber write was not acknowledged");
    out({{outcome: result.upsertedCount ? "created" : result.modifiedCount ? "updated" : "unchanged", imsi: desired.imsi}});
  }}
}}
'''


def _remote(target: Target) -> list[str]:
    if target.kind == "pyhss":
        script = Path(__file__).with_name("_pyhss_remote.py").read_text(encoding="utf-8")
        return [arg.replace("{script}", script) for arg in target.remote_command]
    return list(target.remote_command)


def command_for(target: Target) -> tuple[str, ...]:
    """Build argv using an SSH config alias and shell-quote every remote argument."""
    return ("ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", target.host, shlex.join(_remote(target)))


def _input(target: Target, document: dict[str, Any], *, apply: bool, expected: Any = _UNSPECIFIED) -> str:
    if target.kind == "open5gs":
        return _mongo_script(document, apply=apply, expected=expected)
    value = {"api_url": target.api_url, "apply": apply, "records": document}
    if expected is not _UNSPECIFIED:
        value["expected"] = expected
    return json.dumps(value, separators=(",", ":"))


def preview(target: Target, document: dict[str, Any], *, existing: dict[str, Any] | None = None,
            existing_known: bool = False) -> PushPreview:
    """Return an exact command and masked stdin without executing anything."""
    document = _resolved_document(target, document, existing)
    expected = mask(existing) if existing_known else _UNSPECIFIED
    return PushPreview(target.name, command_for(target), _input(target, mask(document), apply=True, expected=expected),
                       tuple(diff_documents(existing, document)), existing_known)


def _run(target: Target, document: dict[str, Any], apply: bool, runner: Runner, timeout: float,
         expected: Any = _UNSPECIFIED) -> dict[str, Any]:
    try:
        result = runner(list(command_for(target)), input=_input(target, document, apply=apply, expected=expected),
                        text=True, capture_output=True, check=False, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        # stderr, stdout and command exception representations can contain secrets.
        raise StudioError("The SSH core request failed or timed out. Check the target and SSH configuration.") from None
    if result.returncode:
        raise StudioError("The core command failed. Check the target template and permissions; no automatic retry was made.")
    for line in reversed(result.stdout.splitlines()):
        if line.startswith(_PREFIX):
            try:
                payload = json.loads(line[len(_PREFIX):])
                if not isinstance(payload, dict):
                    raise ValueError
                return payload
            except (ValueError, TypeError):
                break
    raise StudioError("The core returned an unrecognised response. Verify the command template before retrying.")


def read_existing(target: Target, document: dict[str, Any], *, runner: Runner = subprocess.run,
                  timeout: float = 30) -> dict[str, Any] | None:
    """Read the existing subscriber for an actual diff; this performs read-only SSH."""
    payload = _run(target, document, False, runner, timeout)
    if "existing" not in payload:
        raise StudioError("The core did not return an existing-subscriber check.")
    existing = payload.get("existing")
    if existing is not None and not isinstance(existing, dict):
        raise StudioError("The core returned an invalid existing-subscriber record.")
    return existing


def push(target: Target, document: dict[str, Any], *, confirmed: bool = False, dry_run: bool = False,
         runner: Runner = subprocess.run, timeout: float = 30,
         expected_existing: Any = _UNSPECIFIED) -> PushResult | PushPreview:
    """Upsert an IMSI, requiring confirmation; dry runs never execute SSH."""
    if dry_run:
        return preview(target, document)
    if not confirmed:
        raise ConfirmationRequired(f"Confirm writing subscriber data to the live core target {target.name}.")
    # Always inspect before writing; the remote program independently re-checks.
    current = read_existing(target, document, runner=runner, timeout=timeout)
    if expected_existing is not _UNSPECIFIED and (
        (current is None) != (expected_existing is None) or
        _managed_state(current, document) != _managed_state(expected_existing, document)
    ):
        raise StudioError("The subscriber changed since preview. Preview the changes again before pushing.")
    effective = _resolved_document(target, document, current)
    payload = _run(target, effective, True, runner, timeout, expected=current)
    if payload.get("outcome") not in {"created", "updated", "unchanged"}:
        raise StudioError("The core did not report a recognised provisioning outcome.")
    imsi = document.get("imsi") if target.kind == "open5gs" else document.get("auc", {}).get("imsi")
    if payload.get("imsi") != imsi:
        raise StudioError("The core response did not match the requested IMSI.")
    records = payload.get("records", {})
    if not isinstance(records, dict) or any(v not in {"created", "updated", "unchanged"} for v in records.values()):
        raise StudioError("The core returned invalid per-record outcomes.")
    return PushResult(target.name, imsi, payload["outcome"], records)


def _managed_state(existing: dict[str, Any] | None, document: dict[str, Any]) -> dict[str, Any]:
    before = _flatten(existing or {})
    return {key: before.get(key) for key in _flatten(document) if key not in {"security.sqn", "auc.sqn"}}


def _resolved_document(target: Target, document: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
    if target.kind != "pyhss" or not existing:
        return document
    result = copy.deepcopy(document)
    auc, apns = existing.get("auc") or {}, existing.get("_apn_ids") or {}
    result["subscriber"]["auc_id"] = auc.get("auc_id")
    result["subscriber"]["default_apn"] = apns.get("internet")
    if "internet" in apns and "ims" in apns:
        result["subscriber"]["apn_list"] = f'{apns["internet"]},{apns["ims"]}'
    return result
