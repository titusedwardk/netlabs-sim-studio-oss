"""Desktop entry point. Real engine imports occur only after CLI parsing."""
from __future__ import annotations

import argparse
import sys

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QAction, QKeySequence, QColor
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QListWidget, QListWidgetItem,
    QStackedWidget, QProgressBar, QMessageBox, QFrame, QSplashScreen,
    QFileDialog,
)
from netlabs_sim_studio.api import APP_NAME
from .context import Context
from .dialogs import AdmDialog, ReviewDialog, SnapshotsDialog, AboutDialog
from .tabs import load_tabs, SECTIONS
from .theme import stylesheet, icon, NavigationDelegate, PALETTES, load_fonts, logo_pixmap, splash_pixmap, app_icon, resolve_mode, palette
from .widgets import decoded, text_value


class MainWindow(QMainWindow):
    """Sidebar desktop shell with a persistent card strip and non-blocking busy status."""
    def __init__(self, ctx: Context):
        super().__init__()
        load_fonts()
        self.ctx = ctx
        help_menu = self.menuBar().addMenu('Help')
        export = help_menu.addAction('Export diagnostics…')
        export.triggered.connect(self._export_diagnostics)
        self.setWindowTitle('netLabs!UG SIM Studio')
        self.setWindowIcon(app_icon())
        self.resize(1440, 900)
        self.setMinimumSize(1080, 740)
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 8)
        outer.setSpacing(8)
        self.header = QWidget()
        self.header.setObjectName('header')
        header = QVBoxLayout(self.header)
        header.setContentsMargins(24, 12, 24, 12)
        header.setSpacing(12)
        top = QHBoxLayout()
        self.reader = QLabel('No reader selected')
        self.reader.setProperty('role', 'help')
        top.addWidget(self.reader)
        top.addStretch()
        top.addWidget(QLabel('Profile'))
        self.profile = QComboBox()
        self.profile.setMinimumContentsLength(20)
        self.profile.setMinimumWidth(230)
        self.profile.setAccessibleName('Card profile')
        self.profile.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.profile.addItem('Automatic detection', None)
        self.profile.setToolTip('Override card detection only when you know the card model. Access rules still apply.')
        self.profile.activated.connect(self._override)
        top.addWidget(self.profile)
        self.adm = QPushButton('ADM · unknown')
        self.adm.setProperty('chip', 'neutral')
        self.adm.clicked.connect(ctx.request_adm)
        top.addWidget(self.adm)
        self.vault = QPushButton('Vault · off')
        self.vault.setObjectName('vaultChip')
        self.vault.setProperty('chip', 'neutral')
        self.vault.setAccessibleName('Credential vault')
        self.vault.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vault.clicked.connect(self._activate_vault)
        top.addWidget(self.vault)
        self.pending = QPushButton('Pending changes')
        self.pending.setObjectName('pendingButton')
        self.pending.setProperty('variant', 'primary')
        self.pending.setAccessibleName('Review pending changes: 0')
        self.pending_badge = QLabel('0', self.pending)
        self.pending_badge.setObjectName('pendingCount')
        self.pending_badge.setFixedHeight(20)
        self.pending_badge.setMinimumWidth(20)
        self.pending_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pending_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.pending.clicked.connect(self._review)
        top.addWidget(self.pending)
        header.addLayout(top)
        details = QHBoxLayout()
        self.card_labels = {}
        for name in ['ICCID', 'IMSI', 'PLMN', 'SPN']:
            label = QLabel(f'{name}  —')
            if name in {'ICCID', 'IMSI'}:
                label.setProperty('role', 'mono')
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            details.addWidget(label, 1)
            self.card_labels[name] = label
        header.addLayout(details)
        self.unrestricted_banner = QLabel('Unrestricted APDU mode is unlocked for this session. All commands are allowed.')
        self.unrestricted_banner.setObjectName('rejectBadge')
        self.unrestricted_banner.setWordWrap(True)
        self.unrestricted_banner.hide()
        ctx.subscribe('unrestricted-apdu', lambda on: self.unrestricted_banner.setVisible(bool(on)))
        middle = QHBoxLayout()
        sidebar = QWidget()
        sidebar.setObjectName('sidebar')
        sidebar.setFixedWidth(216)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 20, 12, 12)
        side.setSpacing(8)
        self.brand_logo = QLabel()
        self.brand_logo.setAccessibleName('netLabs!UG')
        self.brand_logo.setFixedSize(188, 54)
        side.addWidget(self.brand_logo)
        sub = QLabel('SIM Studio')
        sub.setObjectName('studioBrand')
        side.addWidget(sub)
        side.addSpacing(4)
        self.navigation = QListWidget()
        self.navigation.setObjectName('navigation')
        self.navigation.setIconSize(QSize(18, 18))
        self.navigation.setItemDelegate(NavigationDelegate(self.navigation))
        self.navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.addWidget(self.navigation, 1)
        snapshots = QPushButton('Snapshots…')
        snapshots.setProperty('variant', 'secondary')
        snapshots.clicked.connect(self._snapshots)
        side.addWidget(snapshots)
        about = QPushButton('About SIM Studio')
        about.setObjectName('aboutButton')
        about.setProperty('variant', 'ghost')
        about.clicked.connect(self.show_about)
        side.addWidget(about)
        self.stack = QStackedWidget()
        self.overlay = QFrame(self.stack)
        self.overlay.setObjectName('panel')
        overlay_layout = QVBoxLayout(self.overlay)
        self.overlay_text = QLabel('Working…')
        self.overlay_text.setObjectName('section')
        overlay_layout.addWidget(self.overlay_text)
        overlay_spinner = QProgressBar()
        overlay_spinner.setRange(0, 0)
        overlay_spinner.setTextVisible(False)
        overlay_layout.addWidget(overlay_spinner)
        self.overlay.hide()
        self.modules = load_tabs()
        self.pages = []
        section_starts = {titles[0]: section for section, titles in SECTIONS}
        for module in self.modules:
            page = module.create_page(ctx)
            self.pages.append(page)
            self.stack.addWidget(page)
            category = self._category(module.TITLE)
            item = QListWidgetItem(icon(category), module.TITLE)
            item.setData(Qt.ItemDataRole.UserRole, section_starts.get(module.TITLE))
            self.navigation.addItem(item)
        self.navigation.currentRowChanged.connect(self.stack.setCurrentIndex)
        if self.pages:
            self.navigation.setCurrentRow(0)
        middle.addWidget(sidebar)
        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(8)
        content.addWidget(self.header)
        content.addWidget(self.unrestricted_banner)
        content.addWidget(self.stack, 1)
        middle.addLayout(content, 1)
        outer.addLayout(middle, 1)
        self.busy_panel = QWidget()
        busy = QHBoxLayout(self.busy_panel)
        busy.setContentsMargins(6, 2, 6, 2)
        self.spinner = QProgressBar()
        self.spinner.setRange(0, 0)
        self.spinner.setFixedWidth(110)
        self.spinner.setFixedHeight(10)
        self.spinner.setTextVisible(False)
        busy.addWidget(self.spinner)
        self.busy_text = QLabel()
        busy.addWidget(self.busy_text)
        busy.addStretch()
        outer.addWidget(self.busy_panel)
        self.busy_panel.hide()
        self.notification = QLabel('Ready. Connect a card to begin.')
        self.notification.setObjectName('statusText')
        self.notification.setWordWrap(True)
        outer.addWidget(self.notification)
        ctx.busy_changed.connect(self._busy)
        ctx.progress.connect(lambda n, total, path: self.busy_text.setText(f'Reading {n}/{total} · {path}'))
        ctx.notice.connect(self._notice)
        ctx.pending_changed.connect(self._pending_chip)
        ctx.adm_requested.connect(self._adm)
        ctx.subscribe('card', self._card)
        ctx.subscribe('snapshot', self._snapshot)
        ctx.subscribe('profiles', self._profiles)
        ctx.subscribe('adm', lambda _: self._adm_chip())
        ctx.subscribe('vault', self._vault_chip)
        ctx.subscribe('settings', lambda _: self._theme())
        self._theme()
        QApplication.styleHints().colorSchemeChanged.connect(self._theme)
        self._shortcut('Review pending changes', 'Ctrl+Return', self._review)
        self._shortcut('Read all files', 'Ctrl+R', ctx.read_all)
        self._shortcut('Verify ADM', 'Ctrl+Shift+A', self._adm)
        self._shortcut('Snapshots', 'Ctrl+Shift+S', self._snapshots)
        self._shortcut('Quit', QKeySequence.StandardKey.Quit, self.close)
        self._profiles(ctx.profiles)
        self._card(ctx.session().info if ctx.session() else None)
        if ctx.snapshot():
            self._snapshot(ctx.snapshot())
        self._vault_chip(ctx.vault())
        self.vault_timer = QTimer(self)
        self.vault_timer.setInterval(1000)
        self.vault_timer.timeout.connect(lambda: self._vault_chip(ctx.vault()))
        self.vault_timer.start()

    @staticmethod
    def _category(title):
        return {'Card': 'card', 'Overview': 'overview', 'Network': 'network',
                'Authentication': 'key', 'AKA test': 'shield', 'PINs': 'shield',
                'Vault': 'key', 'Core network': 'deploy', 'Batch': 'deploy',
                'Expert': 'terminal', 'Settings': 'settings'}.get(title, 'files')

    def _pending_chip(self, count):
        self.pending_badge.setText(str(count))
        self.pending.setAccessibleName(f'Review pending changes: {count}')
        self._position_badge()

    def _position_badge(self):
        self.pending_badge.adjustSize()
        self.pending_badge.move(self.pending.width() - self.pending_badge.width() - 10,
                                (self.pending.height() - self.pending_badge.height()) // 2)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'pending_badge'):
            self._position_badge()

    def _shortcut(self, name, shortcut, callback):
        action = QAction(name, self)
        action.setShortcut(shortcut)
        action.triggered.connect(callback)
        self.addAction(action)

    def _theme(self, *_):
        mode = resolve_mode(self.ctx.settings().get('theme', 'system'))
        # Settings notifications also include vault/preferences changes. Reapplying
        # identical QSS repolishes every widget on every page and dominates tests.
        if getattr(self, '_theme_mode', None) == mode:
            return
        self._theme_mode = mode
        self.setPalette(palette(mode))
        self.setStyleSheet(stylesheet(mode))
        pixmap = logo_pixmap(mode, 188)
        pixmap.setDevicePixelRatio(2)
        self.brand_logo.setPixmap(pixmap)
        for n, module in enumerate(self.modules):
            self.navigation.item(n).setIcon(icon(self._category(module.TITLE), PALETTES[mode]['accent']))
        self.navigation.itemDelegate().header_colour = QColor(PALETTES.get(mode, PALETTES['dark'])['muted'])
        self.navigation.viewport().update()
        QTimer.singleShot(0, self._position_badge)

    def _profiles(self, profiles):
        self.profile.clear()
        self.profile.addItem('Automatic detection', None)
        for key, name in profiles:
            self.profile.addItem(name, key)

    def _override(self, index):
        if self.ctx.session():
            self.ctx.connect_card(self.ctx.session().info.reader.index, self.profile.itemData(index))

    def _card(self, info):
        self.reader.setText(info.reader.name if info else 'No card connected')
        for name, label in self.card_labels.items():
            label.setText(f'{name}  {info.iccid if info and name == "ICCID" else "—"}')
        self._adm_chip()
        if info:
            self.profile.setItemText(0, 'Auto · ' + info.profile_id)
            if info.profile_overridden:
                self.profile.setCurrentIndex(max(0, self.profile.findData(info.profile_id)))
        else:
            self.profile.setItemText(0, 'Automatic detection')
        if info:
            self.reader.setToolTip(f'{info.profile_name} · ATR {info.atr}')

    def _snapshot(self, snapshot):
        imsi = text_value(decoded(snapshot, 'EF.IMSI'), 'imsi')
        self.card_labels['IMSI'].setText('IMSI  ' + imsi)
        self.card_labels['SPN'].setText('SPN  ' + text_value(decoded(snapshot, 'EF.SPN'), 'spn', 'name'))
        mnc = text_value(decoded(snapshot, 'EF.AD'), 'mnc_length', 'mnc_len')
        self.card_labels['PLMN'].setText('PLMN  ' + (f'{imsi[:3]} / {imsi[3:3 + int(mnc)]}' if imsi.isdigit() and mnc in {'2', '3'} else 'Read EF.AD for MNC length'))

    def _adm_chip(self):
        status = self.ctx.adm
        text = 'blocked' if status.blocked else ('verified' if status.verified else ('locked · tries unknown' if status.remaining is None else f'locked · {status.remaining} tries'))
        self.adm.setText('ADM · ' + text)
        self.adm.setProperty('chip', 'danger' if status.blocked else ('ok' if status.verified else 'neutral'))
        self.adm.style().unpolish(self.adm)
        self.adm.style().polish(self.adm)
        self.adm.setEnabled(self.ctx.session() is not None)

    def _vault_chip(self, vault):
        self.vault.setText('Vault · ' + ('unlocked' if vault.unlocked else ('locked' if vault.enabled else 'off')))
        kind = 'ok' if vault.unlocked else ('info' if vault.enabled else 'neutral')
        if self.vault.property('chip') != kind:
            self.vault.setProperty('chip', kind)
            self.vault.style().unpolish(self.vault)
            self.vault.style().polish(self.vault)
        self.vault.setToolTip('Click to turn on the vault with your passphrase.' if not vault.enabled else
                             'Click to unlock the vault with your passphrase.' if not vault.unlocked else
                             'Click to open the Vault tab to lock, turn off or manage credentials.')

    def _activate_vault(self):
        if self.ctx._jobs:
            return
        for n, module in enumerate(self.modules):
            if module.TITLE == 'Vault':
                self.navigation.setCurrentRow(n)
                self.pages[n].activate()
                return

    def _busy(self, busy, text):
        self.busy_panel.setVisible(busy)
        self.busy_text.setText(text)
        self.overlay_text.setText(text)
        self.overlay.setGeometry(max(10, self.stack.width() // 2 - 220), 12, 440, 82)
        self.overlay.setVisible(busy)
        if busy:
            self.overlay.raise_()
        self.stack.setEnabled(not busy)
        # Readers and navigation stay responsive. Block duplicate state-changing actions.
        self.pending.setEnabled(not busy)
        self.profile.setEnabled(not busy)
        self.vault.setEnabled(not busy)

    def _notice(self, text, level):
        self.notification.setText(text)
        self.notification.setObjectName('danger' if level == 'error' else ('warning' if level == 'warn' else 'muted'))
        self.notification.style().unpolish(self.notification)
        self.notification.style().polish(self.notification)

    def _show(self, dialog):
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def show_about(self):
        """Shared About entry point for the sidebar and Settings page."""
        self._show(AboutDialog(self.ctx.settings().get('theme', 'system'), self))

    def _export_diagnostics(self):
        from netlabs_sim_studio.diagnostics import export_diagnostics
        filename, _ = QFileDialog.getSaveFileName(
            self, 'Export diagnostics', 'sim-studio-diagnostics.json', 'JSON (*.json)')
        if filename:
            try:
                export_diagnostics(filename, self.ctx.readers)
            except OSError:
                self.ctx.notify('Cannot save diagnostics to the selected file.', 'error')
            else:
                self.ctx.notify('Diagnostics exported.')

    def _adm(self):
        if self.ctx.session():
            self._show(AdmDialog(self.ctx, self))
        else:
            self.ctx.notify('Connect a card before verifying ADM.', 'warn')

    def _review(self):
        if self.ctx._jobs:
            self.ctx.notify('Wait for the current card operation before reviewing changes.', 'warn')
            return
        self._show(ReviewDialog(self.ctx, self))

    def _snapshots(self):
        self._show(SnapshotsDialog(self.ctx, self))

    def closeEvent(self, event):
        self.ctx.shutdown()
        event.accept()


def main(argv: list[str] | None = None) -> int:
    """Start the desktop app; ``--fake[=profile,...]`` never imports the real service."""
    parser = argparse.ArgumentParser(prog='netlabs-sim-studio', description=APP_NAME)
    parser.add_argument('--fake', nargs='?', const='sysmo-sja2', metavar='PROFILES', help='Use in-memory cards: sysmo-sja2,sysmo-sja5,eastcompeace,generic')
    args = parser.parse_args(argv)
    from netlabs_sim_studio.diagnostics import Diagnostics
    app = QApplication.instance() or QApplication([sys.argv[0]])
    diagnostics = Diagnostics(app)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName('netLabs!UG')
    load_fonts()
    app.setWindowIcon(app_icon())
    splash = QSplashScreen(splash_pixmap())
    splash.show()
    app.processEvents()
    try:
        if args.fake is not None:
            profiles = args.fake.split(',')
            valid = {'sysmo-sja2', 'sysmo-sja5', 'eastcompeace', 'generic'}
            if any(p not in valid for p in profiles):
                raise ValueError('Unknown fake card profile. Choose sysmo-sja2, sysmo-sja5, eastcompeace or generic.')
            from netlabs_sim_studio.engine.fake import FakeCardService
            service = FakeCardService(cards=dict(enumerate(profiles)))
        else:
            from netlabs_sim_studio.engine import create_service
            service = create_service()
    except Exception as exc:
        splash.close()
        QMessageBox.critical(None, 'Card engine unavailable', f'Cannot start the card engine: {exc}\nInstall the engine package or use --fake with a supported profile.')
        diagnostics._exception(type(exc), exc, exc.__traceback__)
        diagnostics.close()
        return 1
    ctx = Context(service)
    splash.setPixmap(splash_pixmap(ctx.settings().get('theme', 'system')))
    window = MainWindow(ctx)
    window.show()
    splash.finish(window)
    ctx.start()
    app.aboutToQuit.connect(ctx.shutdown)
    try:
        return app.exec()
    finally:
        diagnostics.close()


if __name__ == '__main__':
    raise SystemExit(main())
