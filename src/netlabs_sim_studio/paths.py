"""Per-user data locations for Linux, macOS and Windows."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .api import APP_ID


def data_dir() -> Path:
    override = os.environ.get("NETLABS_SIM_STUDIO_HOME")
    if override:
        base = Path(override)
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_ID
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_ID
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_ID
    base.mkdir(parents=True, exist_ok=True, **({} if sys.platform == 'win32' else {'mode': 0o700}))
    return base


def sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True, **({} if sys.platform == 'win32' else {'mode': 0o700}))
    return p


def snapshots_dir() -> Path: return sub("snapshots")      # snapshots/<iccid>/<ts>.json
def cards_dir() -> Path: return sub("cards")              # cards/<iccid>.json  (non-secret facts)
def audit_dir() -> Path: return sub("audit")              # audit/<yyyy-mm>.jsonl
def settings_file() -> Path: return data_dir() / "settings.json"
def vault_file() -> Path: return data_dir() / "vault.bin"
