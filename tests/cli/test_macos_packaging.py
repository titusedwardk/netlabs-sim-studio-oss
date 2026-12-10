"""Exercise staging/signing control flow with local dummy platform tools."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.name == 'nt', reason='POSIX mock executables; native Windows has MSI CI')

MOCK_TOOL = r'''
import json
import os
from pathlib import Path
import shutil
import sys
name = Path(sys.argv[0]).name
args = sys.argv[1:]
with Path(os.environ['MOCK_LOG']).open('a') as log:
    log.write(json.dumps([name, args]) + '\n')
if name == 'uname':
    print('Darwin' if args == ['-s'] else 'arm64')
elif name == 'build-python':
    if args[:2] == ['-m', 'PyInstaller']:
        app = Path(args[args.index('--distpath') + 1]) / 'netLabs!UG SIM Studio.app'
        (app / 'Contents/MacOS').mkdir(parents=True)
        (app / 'Contents/Resources').mkdir()
        (app / 'Contents/MacOS/netlabs-sim-studio').write_text('synthetic executable')
        (app / 'Contents/Info.plist').write_text('synthetic plist')
    else:
        os.execv(sys.executable, [sys.executable, *args])
elif name == 'iconutil':
    Path(args[args.index('-o') + 1]).write_bytes(b'synthetic icon')
elif name == 'ditto':
    if '-c' in args:
        Path(args[-1]).write_bytes(b'synthetic zip')
    else:
        shutil.copytree(args[0], args[1], dirs_exist_ok=True)
elif name == 'hdiutil':
    stage = Path(args[args.index('-srcfolder') + 1])
    assert (stage / 'Applications').is_symlink()
    assert os.readlink(stage / 'Applications') == '/Applications'
    assert (stage / 'netLabs!UG SIM Studio.app/Contents/MacOS/netlabs-sim-studio').is_file()
    Path(args[-1]).write_bytes(b'synthetic dmg')
elif name == 'security' and args[0] == 'find-identity':
    print(' 1) DUMMY "Developer ID Application: Synthetic Test"')
elif name == 'file':
    print('Mach-O 64-bit executable arm64' if args[-1].endswith('netlabs-sim-studio') else 'data')
elif name == 'xcrun' and args[0] == 'notarytool':
    print(json.dumps({'status': os.environ.get('MOCK_NOTARY_STATUS', 'Accepted')}))
'''


def build_environment(tmp_path, signed):
    tools = tmp_path / 'mock tools'
    tools.mkdir()
    names = ('uname', 'build-python', 'iconutil', 'ditto', 'hdiutil', 'security', 'file',
             'xcrun', 'codesign', 'spctl', 'PlistBuddy')
    for name in names:
        tool = tools / name
        tool.write_text(f'#!{sys.executable}\n' + MOCK_TOOL)
        tool.chmod(0o755)
    env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ['PATH'],
               PYTHON=str(tools / 'build-python'), PLIST_BUDDY=str(tools / 'PlistBuddy'),
               BUILD_DIR=str(tmp_path / 'build area'), DIST_DIR=str(tmp_path / 'dist area'),
               MOCK_LOG=str(tmp_path / 'commands.jsonl'))
    for key in ('MACOS_CERT_P12', 'MACOS_CERT_PASSWORD', 'MACOS_SIGN_IDENTITY',
                'APPLE_ID', 'APPLE_TEAM_ID', 'APPLE_APP_PASSWORD'):
        env[key] = ''
    if signed:
        env.update(MACOS_CERT_P12='c3ludGhldGlj', APPLE_ID='test@example.invalid',
                   APPLE_TEAM_ID='SYNTHETIC', APPLE_APP_PASSWORD='synthetic-test-value')
    return env


@pytest.mark.parametrize('signed', [False, True])
def test_macos_stages_applications_link_and_selects_signing_mode(tmp_path, signed):
    env = build_environment(tmp_path, signed)
    result = subprocess.run(['bash', str(ROOT / 'packaging/macos/build-app.sh'), '0.1.0-rc1'],
                            env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert (Path(env['DIST_DIR']) / 'netLabs-SIM-Studio-0.1.0-rc1-arm64.dmg').is_file()
    calls = [json.loads(line) for line in Path(env['MOCK_LOG']).read_text().splitlines()]
    notary_calls = [args for name, args in calls if name == 'xcrun' and args[0] == 'notarytool']
    assert len(notary_calls) == (2 if signed else 0)
    signatures = [args for name, args in calls if name == 'codesign' and '--sign' in args]
    assert signatures
    code_signatures = [args for args in signatures if not args[-1].endswith('.dmg')]
    assert all(('--options' in args) == signed for args in code_signatures)
    if signed:
        assert any(name == 'security' and args[0] == 'delete-keychain' for name, args in calls)
        assert not list(Path(env['BUILD_DIR']).glob('certificate.*'))


def test_macos_rejected_notarisation_stops_before_packaging(tmp_path):
    env = build_environment(tmp_path, True)
    env['MOCK_NOTARY_STATUS'] = 'Invalid'
    result = subprocess.run(['bash', str(ROOT / 'packaging/macos/build-app.sh'), '0.1.0'],
                            env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert 'Notarisation was not accepted' in result.stderr
    assert not list(Path(env['DIST_DIR']).glob('*.dmg'))
    assert not list(Path(env['BUILD_DIR']).glob('certificate.*'))


def test_macos_partial_signing_configuration_fails_before_build(tmp_path):
    env = build_environment(tmp_path, False)
    env['APPLE_ID'] = 'test@example.invalid'
    result = subprocess.run(['bash', str(ROOT / 'packaging/macos/build-app.sh'), '0.1.0'],
                            env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert 'Provide the base64 Developer ID P12 certificate' in result.stderr
    calls = [json.loads(line) for line in Path(env['MOCK_LOG']).read_text().splitlines()]
    assert not any(name == 'build-python' for name, args in calls)
