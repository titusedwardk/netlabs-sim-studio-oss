"""Locate pySim-shell and construct terminal commands without executing them."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import shlex
import shutil
import sys
from collections.abc import Callable


def locate_shell(setting: str | None = None) -> Path:
    """Resolve an explicit script or the installed/source pySim-shell entry point."""
    if setting:
        candidates = [Path(setting).expanduser()]
    else:
        spec = importlib.util.find_spec('pySim')
        candidates = [Path(sys.executable).parent / 'pySim-shell.py',
                      Path(sys.executable).parent / 'Scripts' / 'pySim-shell.py']
        if spec and spec.origin:
            candidates.append(Path(spec.origin).parent.parent / 'pySim-shell.py')
        candidates.append(Path.home() / 'pysim' / 'pySim-shell.py')
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError('Set the pySim-shell.py path in Settings before launching it.')


def shell_arguments(script: Path, reader_index: int) -> list[str]:
    """Build exact script arguments; reader indices are nonnegative integers."""
    if isinstance(reader_index, bool) or not isinstance(reader_index, int) or reader_index < 0:
        raise ValueError('The reader index must be a nonnegative integer.')
    executable = sys.executable
    if getattr(sys, 'frozen', False):
        # A frozen GUI executable is not a general Python interpreter. pySim's
        # interactive shell needs a separate Python/pySim installation.
        executable = shutil.which('python3') or shutil.which('python')
        if not executable:
            raise FileNotFoundError('Install Python and pySim on PATH to launch pySim-shell from a frozen app.')
    elif Path(executable).name.lower() == 'pythonw.exe':
        executable = str(Path(executable).with_name('python.exe'))
    return [executable, str(script), '-p', str(reader_index)]


def mac_launcher_content(script: Path, reader_index: int) -> str:
    """Return a safely quoted Terminal .command launcher with no credentials."""
    return '#!/bin/sh\nexec ' + shlex.join(shell_arguments(script, reader_index)) + '\n'


def terminal_command(script: Path, reader_index: int, *, platform: str = sys.platform,
                     which: Callable[[str], str | None] = shutil.which,
                     mac_launcher: Path | None = None) -> list[str]:
    """Construct a terminal-emulator command; never start a process here."""
    args = shell_arguments(script, reader_index)
    if platform == 'darwin':
        if mac_launcher is None:
            raise ValueError('A .command launcher path is required for macOS Terminal.')
        return ['open', '-a', 'Terminal', str(mac_launcher)]
    if platform == 'win32':
        executable = which('wt.exe')
        if executable:
            return [executable, 'new-tab', '--', *args]
        # CALL avoids cmd's special stripping of an initial quoted executable
        # when both the Python and script paths contain spaces. Reject cmd
        # expansion/metacharacters rather than treating a path as shell input.
        if any(any(char in arg for char in '%!&|<>^()"\r\n') for arg in args):
            raise ValueError('Use Windows Terminal (wt.exe) for pySim-shell paths containing shell metacharacters.')
        return [which('cmd.exe') or 'cmd.exe', '/d', '/k', 'call', *args]
    for name, separator in (('x-terminal-emulator', '-e'), ('gnome-terminal', '--'), ('konsole', '-e')):
        executable = which(name)
        if executable:
            return [executable, separator, *args]
    raise FileNotFoundError('Install x-terminal-emulator, gnome-terminal or konsole to launch pySim-shell.')
