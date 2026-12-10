"""User-editable SSH command templates, stored in the application data dir."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from netlabs_sim_studio import paths
from netlabs_sim_studio.api import StudioError
from netlabs_sim_studio.vault import atomic_write


@dataclass(frozen=True)
class Target:
    """SSH alias plus remote argv; never interpolate subscriber data into argv."""

    name: str
    host: str = "core1"
    kind: str = "open5gs"
    remote_command: tuple[str, ...] = ("kubectl", "--context", "lab", "-n", "open5gs", "exec", "-i",
                                       "deploy/open5gs-mongodb", "-c", "mongodb", "--", "mongosh", "--quiet", "open5gs")
    api_url: str = "http://127.0.0.1:8080"
    verify_on_first_use: bool = True

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.@-]+", self.host) or self.host.startswith("-"):
            raise StudioError("The SSH target must be a host alias from your SSH config.")
        if self.kind not in {"open5gs", "pyhss"} or not self.remote_command:
            raise StudioError("A core target needs a supported kind and a remote command.")
        if any(not isinstance(arg, str) or "\0" in arg for arg in self.remote_command):
            raise StudioError("The target command must be a list of valid arguments.")
        if not re.fullmatch(r"https?://[A-Za-z0-9.:[\]-]+(?::[0-9]+)?", self.api_url):
            raise StudioError("The PyHSS API URL must be an HTTP origin without credentials or a path.")


DEFAULT_TARGETS = {
    "lab": Target("lab"),
    "lab-ims": Target("lab-ims", kind="pyhss", remote_command=("kubectl", "--context", "lab", "-n", "ims",
                         "exec", "-i", "deploy/ims-pyhss", "-c", "pyhss", "--", "python3", "-c", "{script}")),
}


def targets_file() -> Path:
    """Location of user-maintained named core targets."""
    return paths.data_dir() / "core-targets.json"


def save_targets(targets: dict[str, Target]) -> None:
    """Atomically store target templates without touching other settings."""
    atomic_write(targets_file(), json.dumps({name: asdict(target) for name, target in targets.items()}, indent=2).encode())


def load_targets() -> dict[str, Target]:
    """Load targets, creating documented defaults on first use."""
    path = targets_file()
    if not path.exists():
        save_targets(DEFAULT_TARGETS)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        result = {}
        for name, item in value.items():
            item = dict(item, name=name)
            item["remote_command"] = tuple(item["remote_command"])
            result[name] = Target(**item)
        return result
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise StudioError("Core targets could not be loaded; check core-targets.json.") from exc
