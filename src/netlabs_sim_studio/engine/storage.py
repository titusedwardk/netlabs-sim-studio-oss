"""Private atomic JSON writes and JSON-safe decoder conversion."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

_WINDOWS = sys.platform == 'win32'


def json_safe(value: Any) -> Any:
    """Recursively normalize pySim/Construct results to JSON-serialisable values."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items() if not str(k).startswith('_')}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [json_safe(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def atomic_json(path: Path, value: Any) -> None:
    """Replace UTF-8 JSON atomically, with mode 0600 on Unix and inherited ACLs on Windows."""
    path.parent.mkdir(parents=True, exist_ok=True, **({} if _WINDOWS else {'mode': 0o700}))
    fd, name = tempfile.mkstemp(prefix='.studio-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            if not _WINDOWS:
                os.fchmod(stream.fileno(), 0o600)
            json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        if not _WINDOWS and hasattr(os, 'O_DIRECTORY'):
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)
