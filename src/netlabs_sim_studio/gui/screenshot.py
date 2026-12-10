"""Render all tabs using doubles or the real in-memory engine, never hardware.

Run from the source checkout::

    PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m netlabs_sim_studio.gui.screenshot /tmp/sim-studio-shots

The test double is deliberately loaded from tests/gui; it is not a production fallback.
"""
from __future__ import annotations
import argparse
import importlib.util
import os
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QAbstractAnimation, QCoreApplication, QEvent, Qt, QRect
from PySide6.QtGui import QImage, QPainter, QColor, QFont
from PySide6.QtWidgets import QApplication, QScrollArea, QSplashScreen
from .app import MainWindow
from .context import Context
from .vault_switch import VaultSwitch
from .theme import PALETTES, splash_pixmap


PROFILES = ('sysmo-sja2', 'sysmo-sja5', 'eastcompeace', 'generic')


def contact_sheet(captures: list[tuple[Path, str]], destination: Path, mode: str) -> Path:
    """Tile labelled thumbnails without changing the full-resolution captures."""
    columns, width, height = 5, 360, 254
    rows = (len(captures) + columns - 1) // columns
    sheet = QImage(columns * width, max(1, rows) * height, QImage.Format.Format_RGB32)
    sheet.fill(QColor(PALETTES[mode]['bg']))
    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    font = QFont('Instrument Sans')
    font.setPixelSize(12)
    painter.setFont(font)
    painter.setPen(QColor(PALETTES[mode]['text']))
    for n, (path, label) in enumerate(captures):
        x, y = n % columns * width, n // columns * height
        painter.drawImage(QRect(x + 4, y + 4, width - 8, 220), QImage(str(path)))
        painter.drawText(QRect(x + 8, y + 226, width - 16, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
    painter.end()
    path = destination / f'contact-sheet-{mode}.png'
    if not sheet.save(str(path)):
        raise RuntimeError(f'Could not save contact sheet {path}.')
    return path


def render(destination: Path, mode: str = 'dark', *, real_fake: bool = False, qa_states: bool = False,
           profiles: list[str] | None = None, make_contact_sheet: bool = False) -> list[Path]:
    """Capture each tab with a synthetic card in an isolated data directory."""
    if qa_states and not real_fake:
        raise ValueError('QA states require --real-fake; no hardware service is supported.')
    selected = list(PROFILES) if profiles is None else profiles
    if not selected or any(p not in PROFILES for p in selected):
        raise ValueError('Choose fake profiles from: ' + ', '.join(PROFILES))
    if profiles is not None and not real_fake:
        raise ValueError('--profiles requires --real-fake.')
    if real_fake:
        from netlabs_sim_studio.engine.fake import FakeCardService
        service = FakeCardService(dict(enumerate(selected)))
        indices = range(len(selected))
    else:
        test_file = Path(__file__).resolve().parents[3] / 'tests/gui/doubles.py'
        if not test_file.is_file():
            raise RuntimeError('Run screenshot from the source checkout containing tests/gui/doubles.py.')
        spec = importlib.util.spec_from_file_location('gui_screenshot_doubles', test_file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        service, indices = module.FakeService(), [0]
    app = QApplication.instance() or QApplication(['sim-studio-screenshot'])
    destination.mkdir(parents=True, exist_ok=True)
    outputs = []
    thumbnails = []
    previous = os.environ.get('NETLABS_SIM_STUDIO_HOME')
    with tempfile.TemporaryDirectory(prefix='sim-studio-screenshot-') as temporary:
        os.environ['NETLABS_SIM_STUDIO_HOME'] = temporary
        ctx = Context(service)
        ctx.settings()['theme'] = mode
        window = MainWindow(ctx)
        window.resize(1440, 900)
        window.show()
        ctx.start()
        def settle():
            deadline = time.monotonic() + 15
            while (ctx.snapshot() is None or ctx._jobs) and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.001)
            if ctx.snapshot() is None or ctx._jobs:
                raise RuntimeError('The fake card did not finish loading within 15 seconds.')
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()

        def capture(target, name, widget=None):
            settle()
            # Capture the final switch position, including worker-triggered changes.
            deadline = time.monotonic() + 1
            while any(s.animation.state() == QAbstractAnimation.State.Running for s in window.findChildren(VaultSwitch)):
                if time.monotonic() >= deadline:
                    raise RuntimeError('The vault switch animation did not finish.')
                app.processEvents()
                time.sleep(0.001)
            output = target / f'{name}.png'
            if not (widget or window).grab().save(str(output)):
                raise RuntimeError(f'Could not save screenshot {output}.')
            outputs.append(output)

        def select(title):
            n = next(n for n, tab in enumerate(window.modules) if tab.TITLE == title)
            window.navigation.setCurrentRow(n)
            settle()
            return window.pages[n]
        try:
            if qa_states:
                splash = QSplashScreen(splash_pixmap(mode))
                splash.show()
                app.processEvents()
                output = destination / 'qa-splash.png'
                if not splash.grab().save(str(output)):
                    raise RuntimeError(f'Could not save screenshot {output}.')
                outputs.append(output)
                splash.close()
            for index in indices:
                ctx.connect_card(index)
                settle()
                target = destination / ctx.session().info.profile_id if real_fake else destination
                target.mkdir(parents=True, exist_ok=True)
                for n, tab in enumerate(window.modules):
                    window.navigation.setCurrentRow(n)
                    app.processEvents()
                    scroll = window.pages[n].findChild(QScrollArea)
                    if scroll:
                        scroll.verticalScrollBar().setValue(0)
                    name = f'{n:02d}-{tab.TITLE.lower().replace(" / ", "-").replace(" ", "-")}'
                    capture(target, name)
                    thumbnails.append((outputs[-1], f'{ctx.session().info.profile_id} · {tab.TITLE}'))
                    if qa_states and scroll and scroll.verticalScrollBar().maximum() > 0 and tab.TITLE != 'Overview':
                        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
                        capture(target, name + '-bottom')
                        scroll.verticalScrollBar().setValue(0)
                if qa_states:
                    # Only deterministic synthetic credentials in an isolated store.
                    # No APDU is sent in unrestricted mode; no network call is made.
                    from netlabs_sim_studio.api import AdmFormat, CardSecrets
                    from netlabs_sim_studio.batch import BatchRun, read_csv
                    if ctx.session().info.profile_id.startswith('sysmo-'):
                        def verified(status):
                            ctx.adm = status
                            ctx.emit('adm', status)
                        ctx.run(lambda: ctx.session().verify_adm('12345678', AdmFormat.ASCII, confirmed=True), verified)
                        settle()
                        auth = select('Authentication')
                        auth.advanced.setChecked(True)
                        auth.parameters.reset_button.click()
                        settle()
                        scroll = auth.findChild(QScrollArea)
                        scroll.ensureWidgetVisible(auth.parameters.constant_controls, 0, 0)
                        capture(target, 'qa-authentication-constants')
                        auth.parameters.edit_sqn.setChecked(True)
                        settle()
                        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
                        capture(target, 'qa-authentication-sqn')
                        auth.parameters.edit_sqn.setChecked(False)
                        if ctx.snapshot().profile_id == 'sysmo-sja5':
                            auth.algorithm.setCurrentIndex(auth.algorithm.findData('tuak'))
                            auth.parameters.edit_tuak.setChecked(True)
                            settle()
                            scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
                            capture(target, 'qa-authentication-tuak')
                            auth.parameters.edit_tuak.setChecked(False)
                        auth.advanced.setChecked(False)
                    ctx.vault().set_enabled(True, 'synthetic screenshot passphrase')
                    ctx.vault().put(CardSecrets(ctx.snapshot().iccid, imsi='001010000000017', ki='11' * 16, opc='22' * 16, algorithm='milenage'))
                    vault = select('Vault')
                    capture(target, 'qa-vault-unlocked')
                    core = select('Core network')
                    core._prefill()
                    core._preview()
                    capture(target, 'qa-core-offline-preview')
                    select('Vault')
                    vault._lock()
                    capture(target, 'qa-vault-locked')
                    ctx.vault().set_enabled(False)
                    capture(target, 'qa-vault-off-retained')
                    batch = select('Batch')
                    csv = Path(temporary) / 'synthetic-batch.csv'
                    csv.write_text(f'ICCID,SPN\n{ctx.snapshot().iccid},QA batch\n')
                    batch.batch = BatchRun(read_csv(csv))
                    batch._refresh()
                    capture(target, 'qa-batch-loaded')
                    batch.batch = None
                    batch._refresh()
                    expert = select('Expert')
                    expert._set_unrestricted(True)
                    scroll = expert.findChild(QScrollArea)
                    scroll.ensureWidgetVisible(expert.command, 0, 100)
                    capture(target, 'qa-expert-unrestricted')
                    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
                    capture(target, 'qa-expert-unrestricted-bottom')
                    expert._set_unrestricted(False)
                    ctx.vault().set_enabled(False)
                    from .dialogs import AdmDialog, ReviewDialog, SnapshotsDialog, AboutDialog
                    from netlabs_sim_studio.api import Change, ChangeSet
                    ctx.queue(ChangeSet('Screenshot only', [Change('MF/ADF.USIM/EF.SPN', '00', old_text='netLabs', new_text='netLabs!UG', description='Synthetic public SPN preview')]))
                    for name, dialog in (('adm', AdmDialog(ctx, window)), ('review', ReviewDialog(ctx, window)),
                                         ('snapshots', SnapshotsDialog(ctx, window)), ('about', AboutDialog(mode, window))):
                        dialog.show()
                        app.processEvents()
                        capture(target, 'qa-dialog-' + name, dialog)
                        dialog.reject()
                    ctx.pending.changes.clear()
                    ctx.pending_changed.emit(0)
        finally:
            window.close()
            app.processEvents()
            if previous is None:
                os.environ.pop('NETLABS_SIM_STUDIO_HOME', None)
            else:
                os.environ['NETLABS_SIM_STUDIO_HOME'] = previous
    if make_contact_sheet:
        outputs.append(contact_sheet(thumbnails, destination, mode))
    return outputs


def main(argv=None) -> int:
    """CLI for the source-only, fake-data screenshot helper."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path, nargs='?', help='Output directory (legacy positional form).')
    parser.add_argument('--out', type=Path, help='Output directory.')
    parser.add_argument('--real-fake', action='store_true', help='Use the real engine with all four in-memory profiles.')
    parser.add_argument('--theme', choices=['dark', 'light'], default='dark')
    parser.add_argument('--profiles', nargs='+', help='Fake profile IDs, separated by spaces or commas (default: all four).')
    parser.add_argument('--contact-sheet', action='store_true', help='Also tile all tab captures into one labelled PNG for this theme.')
    parser.add_argument('--qa-states', action='store_true', help='Also capture lower page sections, current auth constants, populated ops pages and unlocked Expert mode (fake cards only).')
    args = parser.parse_args(argv)
    destination = args.out or args.destination
    if destination is None:
        parser.error('Provide --out DIR or a destination directory.')
    profiles = [p for group in args.profiles for p in group.split(',')] if args.profiles else None
    if profiles and (not args.real_fake or any(p not in PROFILES for p in profiles)):
        parser.error('--profiles requires --real-fake and valid profile IDs: ' + ', '.join(PROFILES))
    outputs = render(destination, args.theme, real_fake=args.real_fake, qa_states=args.qa_states,
                     profiles=profiles, make_contact_sheet=args.contact_sheet)
    print(f'Rendered {len(outputs)} fake-card captures to {destination}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
