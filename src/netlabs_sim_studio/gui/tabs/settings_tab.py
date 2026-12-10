"""Non-secret desktop preferences."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QWidget, QComboBox, QHBoxLayout, QLabel, QFrame
from netlabs_sim_studio import paths
from ..widgets import Page, field, FormLayout as QFormLayout

TITLE, ORDER = 'Settings', 150


class SettingsPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'Settings', 'Appearance and defaults for the netLabs!UG testbed. Credentials are stored only in the encrypted vault.')
        self.connection_hint.hide()
        self.body.setSpacing(12)
        appearance = self.panel('Appearance')
        form = QFormLayout()
        form.setSpacing(12)
        appearance.addLayout(form)
        self.theme = QComboBox()
        for label, key in [('Follow operating system', 'system'), ('Dark', 'dark'), ('Light', 'light')]:
            self.theme.addItem(label, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(ctx.settings().get('theme', 'system'))))
        self.theme.setMaximumWidth(560)
        form.addRow('Theme', self.theme)
        panel = self.panel('Test network defaults')
        form = QFormLayout()
        form.setSpacing(12)
        panel.addLayout(form)
        self.mcc = field(form, 'Default MCC', ctx.settings().get('default_mcc', '001'))
        self.mnc = field(form, 'Default MNC', ctx.settings().get('default_mnc', '01'))
        self.spn = field(form, 'Default SPN', ctx.settings().get('default_spn', 'netLabs!UG-5G'))
        self.domain = field(form, 'Default IMS domain', ctx.settings().get('ims_domain', 'ims.mnc001.mcc001.3gppnetwork.org'))
        for edit in (self.mcc, self.mnc, self.spn, self.domain):
            edit.setMaximumWidth(560)
        data = self.panel('Data & snapshots')
        form = QFormLayout()
        form.setSpacing(12)
        data.addLayout(form)
        self.shell = field(form, 'pySim-shell.py path', ctx.settings().get('pysim_shell_path', ''), tip='Leave blank to locate the installed pySim-shell.py or ~/pysim/pySim-shell.py.')
        self.shell.setMaximumWidth(560)
        hint = QLabel('Snapshots and audit records stay on this computer. Card credentials are stored only in the encrypted vault.')
        hint.setWordWrap(True)
        hint.setProperty('role', 'help')
        hint.setObjectName('muted')
        data.addWidget(hint)
        row = QHBoxLayout()
        self.action(row, 'Open snapshot folder', lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.snapshots_dir())))).setProperty('variant', 'secondary')
        row.addStretch()
        data.addLayout(row)
        row = QHBoxLayout()
        row.addStretch()
        self.action(row, 'Save settings', self._save, primary=True).setProperty('variant', 'primary')
        self.body.addLayout(row)
        # The brand job may provide an About entry point on the host window.
        self.about_button = None
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._add_about)
        for frame in self.findChildren(QFrame, 'panel'):
            frame.layout().setContentsMargins(20, 20, 20, 20)
            frame.layout().setSpacing(12)

    def _add_about(self):
        callback = getattr(self.window(), 'show_about', None)
        if not callable(callback):
            callback = getattr(self.window(), '_show_about', None)
        if not callable(callback):
            callback = getattr(self.window(), '_about', None)
        if callable(callback) and self.about_button is None:
            panel = self.panel('About')
            panel.setContentsMargins(20, 20, 20, 20)
            self.about_button = self.action(panel, 'About netLabs!UG SIM Studio', callback)
            self.about_button.setProperty('variant', 'secondary')

    def _card_changed(self, info):
        super()._card_changed(info)
        self.connection_hint.hide()

    def _save(self):
        if not (self.mcc.text().isascii() and self.mcc.text().isdigit() and len(self.mcc.text()) == 3 and self.mnc.text().isascii() and self.mnc.text().isdigit() and len(self.mnc.text()) in {2, 3}):
            self.ctx.notify('Use a 3-digit MCC and a 2- or 3-digit MNC.', 'warn')
            return
        self.ctx.settings().update(theme=self.theme.currentData(), default_mcc=self.mcc.text(), default_mnc=self.mnc.text(), default_spn=self.spn.text(), ims_domain=self.domain.text(), pysim_shell_path=self.shell.text().strip())
        self.ctx.save_settings()
        self.ctx.notify('Settings saved.')


def create_page(ctx: AppContext) -> QWidget:
    """Create settings page."""
    return SettingsPage(ctx)
