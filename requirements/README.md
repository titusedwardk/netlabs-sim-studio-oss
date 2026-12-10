# Release environment

Use Python 3.12 on each target OS.

```sh
python -m pip install --no-deps -r requirements/build.txt
python -m pip install --no-deps --no-build-isolation -r requirements/release.txt
python -m pip install --no-deps --no-build-isolation .
python -m pip install --no-deps -r requirements/test.txt
python -m pip check
```

`release.txt` includes runtime transitive dependencies. pySim is pinned to
revision `2761d16`, and its two Git dependencies use the revisions installed in
the tested development environment. `--no-deps` is intentional: pySim's metadata
still names those Git repositories without revisions. Letting pip resolve that
metadata would fetch their heads instead of this release's pins. Build isolation
is disabled after the pinned build backend has been installed for the same reason.
`pip check` catches missing or incompatible version requirements afterward.

The Windows/macOS-only pins still need validation on their first CI run. Update
this complete set deliberately when dependencies change; do not replace a pin
with an unversioned Git URL. The PNG-to-ICO generator uses the standard library.
