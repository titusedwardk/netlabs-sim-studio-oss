#!/usr/bin/env bash
# Update only the canonical version; no git commands, builds, or network access.
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
version_python="${PYTHON:-${PY:-python3}}"

if [[ $# -ne 1 ]]; then
    printf 'Usage: %s VERSION | --check\nUse N.N.N, N.N.NaN, N.N.NbN, or N.N.NrcN (without v).\n' "$0" >&2
    exit 2
fi

"$version_python" - "$repo_root" "$1" <<'PY'
import os
from pathlib import Path
import re
import sys
import tempfile

root, requested = Path(sys.argv[1]), sys.argv[2]
source = root / "src/netlabs_sim_studio/__init__.py"
content = source.read_text(encoding="utf-8")
number = r"(?:0|[1-9][0-9]*)"
valid_version = re.compile(rf"{number}\.{number}\.{number}(?:(?:a|b|rc){number})?")
assignment = re.compile(r'(?m)^__version__ = "([^"\n]+)"$')
matches = list(assignment.finditer(content))
if len(matches) != 1 or not valid_version.fullmatch(matches[0][1]):
    sys.exit("Expected exactly one valid literal __version__ assignment; no files changed.")
current = matches[0][1]
if requested == "--check":
    print(current)
    sys.exit(0)
if not valid_version.fullmatch(requested):
    sys.exit("Invalid version. Use N.N.N with optional aN, bN, or rcN; no files changed.")
if requested == current:
    print(f"Version already {current}; no files changed.")
    sys.exit(0)
updated = assignment.sub(lambda _: f'__version__ = "{requested}"', content)
temporary = None
try:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                     dir=source.parent, prefix=".version-", delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(updated)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.chmod(source.stat().st_mode & 0o777)
    os.replace(temporary, source)
finally:
    if temporary is not None:
        temporary.unlink(missing_ok=True)
print(f"Version {current} -> {requested} in {source.relative_to(root)}")
print("Check docs/release.md metadata integration gates before building or tagging.")
PY
