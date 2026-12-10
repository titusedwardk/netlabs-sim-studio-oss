from pathlib import Path
import json
import os
import shlex
import subprocess
import sys

import pytest

from netlabs_sim_studio.gui import shell


@pytest.mark.parametrize('index', [-1, True, '0'])
def test_shell_rejects_invalid_reader(index):
    with pytest.raises(ValueError):
        shell.shell_arguments(Path('pySim-shell.py'), index)


def test_windows_terminal_preserves_arguments(monkeypatch):
    monkeypatch.setattr(shell.sys, 'executable', 'C:/Program Files/Python/python.exe')
    script = Path('C:/Card Tools/pySim & shell.py')
    command = shell.terminal_command(script, 2, platform='win32', which=lambda name: 'wt.exe')
    assert command == ['wt.exe', 'new-tab', '--', shell.sys.executable, str(script), '-p', '2']


def test_windows_cmd_fallback_preserves_spaces(monkeypatch):
    monkeypatch.setattr(shell.sys, 'executable', 'C:/Program Files/Python/python.exe')
    script = Path('C:/Card Tools/pySim-shell.py')
    command = shell.terminal_command(script, 0, platform='win32', which=lambda name: None)
    assert command == ['cmd.exe', '/d', '/k', 'call', shell.sys.executable, str(script), '-p', '0']


@pytest.mark.skipif(sys.platform != 'win32', reason='Exercises the native Windows cmd parser in CI')
def test_native_cmd_fallback_executes_only_the_requested_script(tmp_path):
    script = tmp_path / 'Card Tools' / 'synthetic shell.py'
    script.parent.mkdir()
    script.write_text('import json, os, sys\nfrom pathlib import Path\n'
                      'Path(os.environ["SHELL_TEST_RESULT"]).write_text(json.dumps(sys.argv[1:]))\n')
    command = shell.terminal_command(script, 7, platform='win32', which=lambda name: None)
    command[2] = '/c'  # Close the terminal after the synthetic command finishes.
    destination = tmp_path / 'result.json'
    result = subprocess.run(command, env=dict(os.environ, SHELL_TEST_RESULT=str(destination)),
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert json.loads(destination.read_text()) == ['-p', '7']


@pytest.mark.parametrize('character', ['&', '|', '%', '!', '^', '"', '\n'])
def test_cmd_fallback_rejects_expansion_and_shell_operators(character):
    with pytest.raises(ValueError, match='Windows Terminal'):
        shell.terminal_command(Path(f'pySim{character}shell.py'), 0, platform='win32', which=lambda name: None)


def test_existing_linux_and_macos_launchers():
    script = Path('/tmp/Card Tools/pySim-shell.py')
    command = shell.terminal_command(script, 1, platform='linux', which=lambda name: '/bin/terminal')
    assert command[1:] == ['-e', *shell.shell_arguments(script, 1)]
    launcher = Path('/tmp/run.command')
    assert shell.terminal_command(script, 1, platform='darwin', mac_launcher=launcher) == [
        'open', '-a', 'Terminal', str(launcher)]
    assert shlex.split(shell.mac_launcher_content(script, 1).splitlines()[1])[1:] == shell.shell_arguments(script, 1)
    with pytest.raises(FileNotFoundError):
        shell.terminal_command(script, 1, platform='linux', which=lambda name: None)


def test_frozen_shell_needs_an_external_interpreter(monkeypatch):
    monkeypatch.setattr(shell.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(shell.shutil, 'which', lambda name: None)
    with pytest.raises(FileNotFoundError, match='Install Python'):
        shell.shell_arguments(Path('pySim-shell.py'), 0)
    monkeypatch.setattr(shell.shutil, 'which', lambda name: '/external/python')
    assert shell.shell_arguments(Path('pySim-shell.py'), 0)[0] == '/external/python'


def test_locate_shell_in_windows_scripts_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(shell.sys, 'executable', str(tmp_path / 'python.exe'))
    script = tmp_path / 'Scripts/pySim-shell.py'
    script.parent.mkdir()
    script.write_text('# synthetic script')
    assert shell.locate_shell() == script.resolve()
    assert shell.locate_shell(str(script)) == script.resolve()
    with pytest.raises(FileNotFoundError):
        shell.locate_shell(str(tmp_path / 'missing.py'))
