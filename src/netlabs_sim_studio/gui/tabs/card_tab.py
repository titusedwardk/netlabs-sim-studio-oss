"""Reader discovery and card capability inspection."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget
from PySide6.QtWidgets import QComboBox, QTableWidget, QTableWidgetItem, QHeaderView, QProgressBar, QHBoxLayout
from ..presentation import StudioPage as Page, ResponsiveCards, section_card, label
from ..widgets import Chip

TITLE, ORDER = 'Card', 10
CAPABILITY_LABELS = {
    'write_imsi': 'Subscriber identity (IMSI)', 'write_iccid': 'Card serial number (ICCID)',
    'write_msisdn': 'Stored phone number', 'write_spn': 'Provider name',
    'write_ad': 'Network-code length', 'write_acc': 'Access classes',
    'write_plmn_lists': 'Preferred networks', 'write_ehplmn': 'Equivalent home networks',
    'reset_loci': 'Registration state reset', 'write_services': 'Service tables',
    'write_auth_keys': 'Authentication keys', 'select_algorithm': 'Authentication algorithm',
    'tuak': 'TUAK authentication', 'write_milenage_constants': 'Milenage constants',
    'write_sqn_config': 'Sequence-number settings', 'isim': 'IMS application',
    'df_5gs': '5G files', 'write_suci': '5G identity protection', 'create_files': 'Create files',
    'authenticate': 'AKA self-test', 'pin_management': 'PIN management',
}


class CardPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'Card & reader', 'Connect, inspect the profile and check what this card allows before editing.')
        panel = self.panel('Reader connection')
        connection_card = panel.parentWidget()
        self.readers = QComboBox()
        self.readers.setAccessibleName('Reader')
        panel.addWidget(self.readers)
        self.readers.setMaximumWidth(720)
        actions = QHBoxLayout()
        panel.addLayout(actions)
        refresh = self.action(actions, 'Refresh readers', lambda: ctx.run(ctx.service.list_readers, lambda readers: ctx._incoming('readers', readers), busy_text='Refreshing readers…'))
        refresh.setProperty('variant', 'ghost')
        actions.addStretch()
        self.connect_button = self.action(actions, 'Connect', self._connect, primary=True)
        self.connect_button.setEnabled(False)
        hero = self.panel('Connected card')
        identity_card = hero.parentWidget()
        identity = QHBoxLayout()
        self.details = label('No card connected.', name='section')
        identity.addWidget(self.details, 1)
        self.profile_chip = Chip('Waiting for card', 'brand')
        self.profile_chip.setProperty('chip', 'brand')
        self.profile_chip.setObjectName('chip')
        identity.addWidget(self.profile_chip)
        hero.addLayout(identity)
        self.atr = label('ATR appears after connection.', role='mono')
        self.atr.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.atr.setToolTip('Answer to Reset: the card’s public identification bytes.')
        hero.addWidget(self.atr)
        self.applications = QHBoxLayout()
        hero.addLayout(self.applications)
        panel = self.panel('Read card contents')
        panel.addWidget(label('Read the public card files to populate Overview and the programming pages.', role='help', name='muted'))
        self.read = self.action(panel, 'Read all files  ·  Ctrl+R', ctx.read_all)
        self.read.setEnabled(False)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        panel.addWidget(self.progress)
        self.progress_text = label('Connect a card, then read its contents.', role='help', name='muted')
        panel.addWidget(self.progress_text)
        caps = self.panel('Card capabilities')
        caps.addWidget(label('Availability follows this card’s profile and file access rules. ADM is the card’s administrator credential.', role='help', name='muted'))
        self.capabilities = ResponsiveCards(minimum_width=250)
        self.capability_chips = {}
        caps.addWidget(self.capabilities)
        probe_panel = self.panel('Eastcompeace proprietary files')
        self.probe = self.action(probe_panel, 'Probe proprietary files (read-only)', self._probe)
        self.probe.setToolTip('SELECT known candidate files only. No credential verification, secret reads or writes.')
        self.probe_result = label('Check which known vendor files are present. This read-only check does not read key material.', role='help', name='muted')
        probe_panel.addWidget(self.probe_result)
        self.probe_table = QTableWidget(0, 3)
        self.probe_table.setHorizontalHeaderLabels(['Selectable candidate', 'Structure', 'Access rules'])
        self.probe_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.probe_table.horizontalHeader().setStretchLastSection(True)
        self.probe_table.verticalHeader().hide()
        self.probe_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.probe_table.setMinimumHeight(120)
        self.probe_table.hide()
        probe_panel.addWidget(self.probe_table)
        top = ResponsiveCards(minimum_width=420, maximum_columns=2)
        for card in (connection_card, identity_card):
            self.body.removeWidget(card)
            top.add_card(card)
        self.body.insertWidget(0, top)
        ctx.subscribe('readers' , self._readers)
        ctx.subscribe('card', self._details)
        ctx.progress.connect(self._progress)
        self._readers(getattr(ctx, 'readers', []))
        self._details(ctx.session().info if ctx.session() else None)

    def _readers(self, readers):
        self.readers.clear()
        for reader in readers:
            self.readers.addItem(reader.name + (' · card inserted' if reader.card_present else ' · empty'), reader.index)
            if not reader.card_present:
                self.readers.model().item(self.readers.count() - 1).setEnabled(False)
        self.connect_button.setEnabled(any(r.card_present for r in readers))
        session = self.ctx.session()
        current = self.readers.findData(session.info.reader.index) if session else -1
        first = next((i for i, r in enumerate(readers) if r.card_present), -1)
        self.readers.setCurrentIndex(current if current >= 0 else first)

    def _connect(self):
        index = self.readers.currentData()
        if index is not None:
            self.ctx.connect_card(index)

    def _progress(self, current, total, path):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(current)
        name = path.rsplit('/', 1)[-1].removeprefix('EF.')
        self.progress_text.setText(f'{current} of {total} files read · {name}')
        self.progress_text.setToolTip(path)

    def _details(self, info):
        self.read.setEnabled(info is not None)
        self.probe.setEnabled(bool(info and info.profile_id == 'eastcompeace'))
        self.probe_table.setRowCount(0)
        self.probe_table.hide()
        for card in self.capabilities.cards:
            self.capabilities.grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.capabilities.cards.clear()
        self.capability_chips.clear()
        while self.applications.count():
            item = self.applications.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if info is None:
            self.details.setText('Insert a card, then choose Connect.')
            self.profile_chip.setText('Waiting for card')
            self.atr.setText('ATR appears after connection.')
            self.progress.setValue(0)
            self.progress_text.setText('Connect a card, then read its contents.')
            self.probe_result.setText('Connect an Eastcompeace card to check its vendor files.')
            return
        self.readers.setCurrentIndex(self.readers.findData(info.reader.index))
        self.details.setText(info.profile_name)
        self.profile_chip.setText(info.profile_id.removeprefix('sysmo-').upper() if info.profile_id.startswith('sysmo-') else info.profile_id.capitalize())
        self.profile_chip.setToolTip('Profile selected manually.' if info.profile_overridden else 'Profile detected from the card identity.')
        self.atr.setText('ATR  ' + info.atr)
        for application in info.applications:
            name = application.removeprefix('ADF.')
            chip = Chip(name, 'info')
            chip.setObjectName('chip')
            chip.setProperty('chip', 'info')
            chip.setToolTip({'USIM': 'Mobile subscriber application for network access.', 'ISIM': 'IMS application for voice and multimedia services.'}.get(name, 'Application advertised by this card.'))
            self.applications.addWidget(chip)
        self.applications.addStretch()
        self.probe_result.setText('Check known vendor file locations without reading credentials.' if info.profile_id == 'eastcompeace' else 'This optional check is available for Eastcompeace cards.')
        states = self.ctx.capability_states
        for state in states:
            name = CAPABILITY_LABELS.get(state.capability.value, state.capability.value.replace('_', ' ').capitalize())
            card, content = section_card()
            content.setContentsMargins(20, 20, 20, 20)
            content.setSpacing(8)
            chip = Chip(name + (' · available' if state.available else ' · unknown' if 'unknown' in state.reason.lower() else ' · unavailable'))
            chip.setWordWrap(True)
            chip.setProperty('chip', 'ok' if state.available else 'danger' if any(word in state.reason.lower() for word in ('blocked', 'forbidden', '6982', 'must stay off')) else 'neutral')
            chip.setObjectName('available' if state.available else 'rejectBadge' if chip.property('chip') == 'danger' else 'notUpdatedBadge')
            chip.setToolTip(state.reason or 'This profile and file access rules support this operation.')
            content.addWidget(chip)
            reason = state.reason
            if reason.startswith('File absent, update denied, or ARR'):
                reason = 'The file is missing or its access rules do not allow this operation.'
            elif reason == 'unknown — probe read-only':
                reason = 'Support is unknown. Use the read-only vendor-file check below.'
            content.addWidget(label(reason or ('Administrator verification required before writing.' if state.needs_adm else 'Ready to use on this card.'), role='help', name='muted'))
            self.capabilities.add_card(card)
            self.capability_chips[state.capability] = chip

    def _probe(self):
        session = self.ctx.session()
        if not session or session.info.profile_id != 'eastcompeace':
            return
        def read():
            from netlabs_sim_studio.engine.profiles.eastcompeace import EastcompeaceProfile
            return [(path, session.file_info(path)) for path in EastcompeaceProfile().probe_read_only(session)]
        def done(values):
            if self.ctx.session() is not session:
                return
            self.probe_table.setRowCount(len(values))
            self.probe_table.setVisible(bool(values))
            for row, (path, meta) in enumerate(values):
                for col, text in enumerate([path, meta.structure, ', '.join(f'{k}: {v}' for k, v in meta.access.items())]):
                    self.probe_table.setItem(row, col, QTableWidgetItem(text))
            self.probe_result.setText(f'{len(values)} selectable proprietary candidate(s). No secret data was read.' if values else 'No known proprietary candidates were selectable. Key writing remains unknown.')
            self.probe_table.resizeRowsToContents()
            height = self.probe_table.horizontalHeader().height() + sum(self.probe_table.rowHeight(row) for row in range(len(values))) + 4
            self.probe_table.setFixedHeight(max(80, min(260, height)))
        self.ctx.run(read, done, busy_text='Probing proprietary files with SELECT only…')


def create_page(ctx: AppContext) -> QWidget:
    """Create the reader/capability page."""
    return CardPage(ctx)
