"""Argparse CLI on the same service, vault and core API as the desktop app."""
from __future__ import annotations

import argparse
import getpass
import importlib
import json
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Callable, Sequence, TextIO

from netlabs_sim_studio.api import (AdmBlocked, AdmConfirmationRequired, AdmFailed, AdmFormat, Capability,
                                    CardService, Change, ChangeSet, ConfirmationRequired, StudioError)
from netlabs_sim_studio.corenet.builders import SECRET_FIELDS


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="netlabs-sim", description="netLabs!UG SIM Studio command line")
    parser.add_argument("--fake", nargs="?", const="sysmo-sja2", help="Use a fake card profile; never access PC/SC")
    parser.add_argument("--reader", type=int, default=0, help="Reader index (default: 0)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("readers", help="List readers without connecting")
    read = commands.add_parser("read", help="Read and decode the current card; secrets are masked")
    read.add_argument("--json", action="store_true")
    snapshot = commands.add_parser("snapshot", help="Save a non-secret snapshot")
    snapshot.add_argument("output", nargs="?", type=Path)
    restore = commands.add_parser("restore-plan", help="Build a plan from a snapshot without writing the card")
    restore.add_argument("snapshot", type=Path)
    restore.add_argument("--output", type=Path)
    apply = commands.add_parser("apply-plan", help="Apply a JSON ChangeSet after explicit confirmation")
    apply.add_argument("plan", type=Path)
    apply.add_argument("--yes", action="store_true", help="Confirm application of all changes")
    apply.add_argument("--adm-format", choices=[fmt.value for fmt in AdmFormat],
                       help="Explicitly verify one hidden ADM value in this format before applying")
    apply.add_argument("--confirm-adm-risk", action="store_true", help="Confirm an ADM attempt when retries are low or unknown")
    commands.add_parser("adm-status", help="Query ADM retries without trying an ADM value")
    aka = commands.add_parser("aka-test", help="Authenticate a supplied RAND/AUTN challenge")
    aka.add_argument("--rand", required=True, help="16-byte challenge in hex (not a key)")
    aka.add_argument("--autn", required=True, help="16-byte authentication token in hex")
    aka.add_argument("--app", choices=["USIM", "ISIM"], default="USIM")
    core = commands.add_parser("push", help="Build and preview or explicitly push a subscriber")
    core.add_argument("--target", default="lab")
    core.add_argument("--dry-run", action="store_true", help="Print masked command and stdin; never run SSH")
    core.add_argument("--yes", action="store_true", help="Confirm writing to the named live core")
    core.add_argument("--iccid", help="Read keys from an enabled, unlocked vault entry")
    core.add_argument("--imsi")
    core.add_argument("--msisdn", default="")
    core.add_argument("--dnn", default="internet")
    core.add_argument("--sst", type=int, default=1)
    core.add_argument("--sd", default="000001")
    core.add_argument("--mcc", default="001")
    core.add_argument("--mnc", default="01")
    core.add_argument("--no-ims", action="store_true")
    vault = commands.add_parser("vault", help="Manage the opt-in encrypted vault")
    vault_commands = vault.add_subparsers(dest="vault_command", required=True)
    vault_commands.add_parser("on")
    off = vault_commands.add_parser("off")
    off.add_argument("--wipe", action="store_true", help="Remove the encrypted file after disabling")
    off.add_argument("--yes", action="store_true", help="Confirm permanent removal with --wipe")
    vault_commands.add_parser("unlock")
    vault_commands.add_parser("list")
    return parser


def _safe(value: Any) -> Any:
    if is_dataclass(value):
        value = asdict(value)
    if isinstance(value, dict):
        result = {}
        secret = value.get("secret", False)
        for key, item in value.items():
            if (key.lower() in SECRET_FIELDS or (secret and key in {"raw", "records", "decoded", "new_raw", "old_raw", "old_text", "new_text", "description", "error"})) and item is not None:
                result[key] = "**"
            else:
                result[key] = _safe(item)
        return result
    if isinstance(value, (list, tuple)):
        return [_safe(item) for item in value]
    return value


def _write_json(value: Any, output: TextIO) -> None:
    print(json.dumps(_safe(value), indent=2, default=lambda v: v.value), file=output)


def _load_plan(path: Path) -> ChangeSet:
    try:
        item = json.loads(path.read_text(encoding="utf-8"))
        changes = []
        for value in item["changes"]:
            value = dict(value)
            if value.get("requires") is not None:
                value["requires"] = Capability(value["requires"])
            change = Change(**value)
            for raw in (change.new_raw, change.old_raw):
                if raw is not None and (not isinstance(raw, str) or len(raw) % 2 or any(c not in "0123456789abcdefABCDEF" for c in raw)):
                    raise ValueError
            if not isinstance(change.path, str) or not change.path.startswith("MF/"):
                raise ValueError
            if change.record is not None and (type(change.record) is not int or change.record < 1):
                raise ValueError
            if not isinstance(change.secret, bool):
                raise ValueError
            changes.append(change)
        if not isinstance(item["title"], str) or not isinstance(item.get("warnings", []), list) or not all(isinstance(v, str) for v in item.get("warnings", [])):
            raise ValueError
        return ChangeSet(item["title"], changes, item.get("warnings", []))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise StudioError("The plan is not a valid JSON ChangeSet. No card changes were attempted.") from None


def _service(args: argparse.Namespace) -> CardService:
    if args.fake:
        module = importlib.import_module("netlabs_sim_studio.engine.fake")
        profiles = args.fake.split(",")
        return module.FakeCardService({i: profile for i, profile in enumerate(profiles)})
    return importlib.import_module("netlabs_sim_studio.engine").create_service()


def _vault_command(args: argparse.Namespace, output: TextIO, prompt: Callable[[str], str]) -> int:
    from netlabs_sim_studio.vault import open_vault
    vault = open_vault()
    if args.vault_command == "on":
        value = prompt("Vault passphrase: ")
        if not vault.path.exists() and value != prompt("Repeat new passphrase: "):
            raise StudioError("The passphrases did not match.")
        vault.set_enabled(True, value)
        print("Vault enabled. It locks when this command exits.", file=output)
    elif args.vault_command == "off":
        if args.wipe and not args.yes:
            raise ConfirmationRequired("Use vault off --wipe --yes to confirm deleting the encrypted file.")
        vault.set_enabled(False, wipe=args.wipe)
        print("Vault disabled; encrypted file removed." if args.wipe else "Vault disabled; encrypted file retained.", file=output)
    else:
        if args.vault_command == "list" and not vault.enabled:
            print("Vault disabled.", file=output)
            return 0
        vault.unlock(prompt("Vault passphrase: "))
        if args.vault_command == "list":
            for iccid in vault.list():
                print(iccid, file=output)
        else:
            print("Passphrase verified. This CLI process locks the vault on exit; no background unlock is retained.", file=output)
    vault.lock()
    return 0


def _push_command(args: argparse.Namespace, output: TextIO, prompt: Callable[[str], str]) -> int:
    from netlabs_sim_studio.corenet import Subscriber, build_open5gs, build_pyhss
    from netlabs_sim_studio.corenet.push import push
    from netlabs_sim_studio.corenet.targets import load_targets
    from netlabs_sim_studio.vault import open_vault
    target = load_targets().get(args.target)
    if target is None:
        raise StudioError("The requested core target is not configured.")
    if not args.dry_run and not args.yes:
        raise ConfirmationRequired(f"Use --yes to confirm writing to live target {target.name}.")
    entry = None
    vault = open_vault()
    try:
        if args.iccid:
            vault.unlock(prompt("Vault passphrase: "))
            entry = vault.get(args.iccid)
            if entry is None:
                raise StudioError("The requested ICCID is not in the vault.")
        imsi = args.imsi or (entry.imsi if entry else None)
        if not imsi:
            raise StudioError("Supply --imsi or select a vault entry with an IMSI.")
        k = entry.ki if entry and entry.ki else prompt("K (hidden): ")
        opc = entry.opc if entry and entry.opc else prompt("OPc (hidden): ")
        subscriber = Subscriber(imsi, k, opc, msisdn=args.msisdn, dnn=args.dnn, sst=args.sst, sd=args.sd,
                                mcc=args.mcc, mnc=args.mnc, ims=not args.no_ims)
        doc = build_pyhss(subscriber) if target.kind == "pyhss" else build_open5gs(subscriber)
        result = push(target, doc, confirmed=args.yes, dry_run=args.dry_run)
        _write_json(result, output)
    finally:
        vault.lock()
    return 0


def main(argv: Sequence[str] | None = None, *, service: CardService | None = None,
         stdout: TextIO | None = None, stderr: TextIO | None = None,
         passphrase_reader: Callable[[str], str] | None = None) -> int:
    """Run one CLI command. Tests inject a service; no hardware is used at import."""
    arguments = list(argv) if argv is not None else sys.argv[1:]
    # argparse's optional value otherwise consumes the subcommand after --fake.
    commands = {"readers", "read", "snapshot", "restore-plan", "apply-plan", "adm-status", "aka-test", "push", "vault"}
    arguments = ["--fake=sysmo-sja2" if value == "--fake" and (i + 1 == len(arguments) or arguments[i + 1] in commands)
                 else value for i, value in enumerate(arguments)]
    args = _parser().parse_args(arguments)
    output, errors = stdout or sys.stdout, stderr or sys.stderr
    prompt = passphrase_reader or getpass.getpass
    session = None
    card_operation = False
    try:
        if args.command == "vault":
            return _vault_command(args, output, prompt)
        if args.command == "push":
            return _push_command(args, output, prompt)
        # Parse and confirm before creating a real service or connecting.
        plan = None
        if args.command == "apply-plan":
            if not args.yes:
                raise ConfirmationRequired("Use apply-plan --yes to confirm the card changes.")
            plan = _load_plan(args.plan)
        challenge = None
        if args.command == "aka-test":
            try:
                challenge = bytes.fromhex(args.rand), bytes.fromhex(args.autn)
                if any(len(v) != 16 for v in challenge):
                    raise ValueError
            except ValueError:
                raise StudioError("RAND and AUTN must each contain 32 hexadecimal digits.") from None
        card_operation = True
        service = service if service is not None else _service(args)
        if args.command == "readers":
            _write_json(service.list_readers(), output)
            return 0
        session = service.connect(args.reader)
        if args.command == "read":
            snapshot = session.read_all()
            if args.json:
                _write_json(snapshot, output)
            else:
                print(f"ICCID {snapshot.iccid} • {snapshot.profile_id}", file=output)
                for path, value in _safe(snapshot)["files"].items():
                    print(f"{path}: {value.get('decoded') if value.get('decoded') is not None else value.get('raw')}", file=output)
        elif args.command == "snapshot":
            snapshot = session.read_all()
            if args.output:
                from netlabs_sim_studio.vault import atomic_write
                atomic_write(args.output, json.dumps(_safe(snapshot), indent=2).encode())
                print(str(args.output), file=output)
            else:
                saved = importlib.import_module("netlabs_sim_studio.engine.snapshot").save(snapshot)
                print(str(saved), file=output)
        elif args.command == "restore-plan":
            snapshot = importlib.import_module("netlabs_sim_studio.engine.snapshot").load(args.snapshot)
            restored = session.restore_plan(snapshot)
            if args.output:
                from netlabs_sim_studio.vault import atomic_write
                atomic_write(args.output, json.dumps(_safe(restored), indent=2).encode())
                print(str(args.output), file=output)
            else:
                _write_json(restored, output)
        elif args.command == "apply-plan":
            if args.adm_format:
                status = session.adm_status()
                if status.blocked or status.remaining == 0:
                    raise AdmBlocked("ADM is blocked on this card.")
                if not status.verified:
                    if (status.remaining is None or status.remaining <= 3) and not args.confirm_adm_risk:
                        raise AdmConfirmationRequired("ADM retries are low or unknown; explicit risk confirmation is required.")
                    adm = prompt("ADM (hidden, one attempt): ")
                    session.verify_adm(adm, AdmFormat(args.adm_format), confirmed=args.confirm_adm_risk)
            result = session.apply(plan, confirmed=True)
            # The result is an allowlist, so even a poorly labelled input plan
            # cannot leak raw key bytes through the command's output.
            def summary(change: Change) -> dict[str, Any]:
                return {"path": change.path, "record": change.record, "secret": change.secret}
            _write_json({"ok": result.ok, "verified": result.verified,
                         "applied": [summary(change) for change in result.applied],
                         "failed": summary(result.failed) if result.failed else None,
                         "error": "Card update failed; inspect the masked audit log before retrying." if result.error else None,
                         "pre_snapshot_path": result.pre_snapshot_path}, output)
            return 0 if result.ok and result.verified else 1
        elif args.command == "adm-status":
            _write_json(session.adm_status(), output)
        elif args.command == "aka-test":
            response = session.authenticate(*challenge, app=args.app)
            _write_json({"kind": response.kind, "sw": response.sw,
                         "error": "Authentication failed." if response.error else None,
                         "res": "**" if response.res else None, "ck": "**" if response.ck else None,
                         "ik": "**" if response.ik else None, "kc": "**" if response.kc else None,
                         "auts": "**" if response.auts else None}, output)
            return 0 if response.kind == "success" else 1
        return 0
    except (StudioError, OSError, ValueError, ImportError) as exc:
        # Ops errors are written without values; unrelated dependency exceptions
        # receive a generic diagnostic instead of a possibly sensitive traceback.
        if isinstance(exc, AdmConfirmationRequired):
            message = "ADM retries are low or unknown. Review the risk before using --confirm-adm-risk; no ADM value was tried."
        elif isinstance(exc, AdmBlocked):
            message = "ADM is blocked on this card. No further attempts were made."
        elif isinstance(exc, AdmFailed):
            remaining = "unknown" if exc.remaining is None else str(exc.remaining)
            message = f"ADM verification failed. Remaining attempts: {remaining}. No automatic retry was made."
        elif card_operation:
            message = "The card operation failed. Check the reader, card capabilities and masked audit log before retrying."
        else:
            message = str(exc) if isinstance(exc, StudioError) else "The operation failed. Check the input file and installed dependencies."
        print(f"Error: {message}", file=errors)
        return 2
    finally:
        if session is not None:
            try:
                session.close()
            except (OSError, StudioError):
                print("Warning: the reader session could not be closed cleanly.", file=errors)
