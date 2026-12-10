"""Secret-free snapshot persistence, listing, and record-aware differences."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from netlabs_sim_studio import paths
from netlabs_sim_studio.api import FileValue, Snapshot
from .adm import card_id
from .profiles.base import is_secret
from .storage import atomic_json, json_safe


def save(snapshot: Snapshot) -> Path:
    """Save a snapshot atomically, excluding secret paths regardless of caller flags."""
    value = asdict(snapshot)
    value['files'] = {p: asdict(f) for p, f in snapshot.files.items() if not (f.secret or is_secret(p) or is_secret(f.path))}
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    path = paths.snapshots_dir() / card_id(snapshot.iccid) / f'{stamp}.json'
    atomic_json(path, json_safe(value))
    return path


def load(path: str | Path) -> Snapshot:
    """Read a snapshot, dropping any secret EFs from imported files as well."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        card_id(data['iccid'])
        files = {p: FileValue(**value) for p, value in data.pop('files').items()
                 if not (value.get('secret') or is_secret(p) or is_secret(value.get('path', p)))}
        return Snapshot(**data, files=files)
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError('Snapshot file has invalid JSON content or an invalid schema.') from None


def list_snapshots(iccid: str) -> list[Path]:
    """List this card's saved snapshots in chronological filename order."""
    return sorted((paths.snapshots_dir() / card_id(iccid)).glob('*.json'))


def _values(snapshot: Snapshot) -> dict[str, str | None]:
    values = {}
    for path, value in snapshot.files.items():
        if value.secret or is_secret(path) or is_secret(value.path):
            continue
        if value.records is not None:
            values.update({f'{path}#{n}': raw for n, raw in enumerate(value.records, 1)})
        else:
            values[path] = value.raw
    return values


def diff(a: Snapshot, b: Snapshot) -> list[tuple[str, str | None, str | None]]:
    """Compare raw values; record differences are labelled PATH#record (1-based)."""
    left, right = _values(a), _values(b)
    return [(p, left.get(p), right.get(p)) for p in sorted(left.keys() | right.keys())
            if left.get(p) != right.get(p)]
