"""PLMN tables and the netLabs test-network preset."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget
from PySide6.QtWidgets import QComboBox, QTableWidget, QTableWidgetItem, QCheckBox, QHBoxLayout, QPushButton, QLabel, QHeaderView, QStylePainter, QStyleOptionButton, QStyle
from netlabs_sim_studio.api import Capability, PlmnEntry
from ..widgets import field, FormLayout as QFormLayout
from ..presentation import StudioPage as Page, plmn_entries, label
from netlabs_sim_studio import codecs

TITLE, ORDER = 'Network', 40
ACTS = ('utran', 'eutran', 'ngran', 'gsm')


class TechnologyCheck(QCheckBox):
    """Keep a native, keyboard-accessible checkbox centred in its table cell."""
    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        indicator = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        option.rect.setLeft((self.width() - indicator.width()) // 2)
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_CheckBox, option)

    def hitButton(self, position):
        return self.rect().contains(position)


class NetworkPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'Network selection', 'PLMN is the network identity: a three-digit country code (MCC) and two- or three-digit operator code (MNC).')
        preset = self.panel('Move to test PLMN 001 / 01')
        preset.parentWidget().setProperty('tone', 'brand')
        intro = QLabel('Updates the network lists and SPN, suggests an IMSI using the current subscriber number, and resets location files to “not updated”.')
        intro.setWordWrap(True)
        intro.setProperty('role', 'help')
        intro.setObjectName('muted')
        preset.addWidget(intro)
        form = QFormLayout()
        form.setSpacing(12)
        preset.addLayout(form)
        self.imsi = field(form, 'New IMSI', hex=True, tip='The current MSIN (subscriber part) is preserved when it can be identified.')
        self.spn = field(form, 'SPN', ctx.settings().get('default_spn', 'netLabs!UG-5G'))
        self.imsi.setMaximumWidth(560)
        self.spn.setMaximumWidth(560)
        self.spn.setToolTip('Service Provider Name shown by the phone.')
        self.action(preset, 'Queue move to test PLMN', lambda: self.plan('network', 'plan_test_plmn', mcc='001', mnc='01', imsi=self.imsi.text().strip() or None, spn=self.spn.text().strip()), Capability.WRITE_PLMN_LISTS, primary=True)
        panel = self.panel('Preferred network lists')
        self.list_type = QComboBox()
        for title, key in [('HPLMNwAcT · home networks', 'hplmn'), ('OPLMNwAcT · operator preferred', 'oplmn'), ('PLMNwAcT · user preferred', 'plmn'), ('EHPLMN · equivalent home networks', 'ehplmn')]:
            self.list_type.addItem(title, key)
        panel.addWidget(self.list_type)
        self.list_type.setMaximumWidth(560)
        self.list_type.setToolTip('Home, operator-preferred and user-preferred lists include allowed radio technologies. Equivalent home networks use only the network codes.')
        panel.addWidget(label('Networks are tried in list order. AcT means the radio technologies the phone may use for each network.', role='help', name='muted'))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(['MCC', 'MNC', '3G · UTRAN', '4G · E-UTRAN', '5G · NG-RAN', '2G · GSM'])
        self.table.setMinimumHeight(140)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setMinimumSectionSize(72)
        for col in range(6):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch if col < 2 else QHeaderView.ResizeMode.ResizeToContents)
            self.table.horizontalHeaderItem(col).setToolTip(('Mobile Country Code: three digits.', 'Mobile Network Code: two or three digits.', '3G radio access.', '4G / LTE radio access.', '5G radio access.', '2G radio access.')[col])
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        panel.addWidget(self.table)
        self.gate(self.table, Capability.WRITE_PLMN_LISTS, panel)
        row = QHBoxLayout()
        for title, action in [('Add network', self._add), ('Remove selected', lambda: self.table.removeRow(self.table.currentRow()))]:
            button = QPushButton(title)
            button.setProperty('variant', 'secondary' if title == 'Add network' else 'ghost')
            button.clicked.connect(action)
            row.addWidget(button)
        row.addStretch()
        panel.addLayout(row)
        self.list_type.currentIndexChanged.connect(self._selected)
        self.action(panel, 'Queue selected network list', self._queue_list, Capability.WRITE_PLMN_LISTS, primary=True)
        resets = self.panel('Registration recovery')
        resets.addWidget(label('Reset the stored registration state when moving networks. The phone will register again on its next connection.', role='help', name='muted'))
        reset_form = QFormLayout()
        resets.addLayout(reset_form)
        self.mcc = field(reset_form, 'MCC', ctx.settings().get('default_mcc', '001'))
        self.mnc = field(reset_form, 'MNC', ctx.settings().get('default_mnc', '01'))
        self.mcc.setMaximumWidth(560)
        self.mnc.setMaximumWidth(560)
        self.mcc.setToolTip('Mobile Country Code: three digits.')
        self.mnc.setToolTip('Mobile Network Code: two or three digits.')
        self.action(resets, 'Queue location state reset', lambda: self.plan('network', 'plan_reset_loci', mcc=self.mcc.text(), mnc=self.mnc.text()), Capability.RESET_LOCI, primary=True)
        self.action(resets, 'Queue forbidden PLMN list clear', lambda: self.plan('network', 'plan_plmn_lists', clear_fplmn=True), Capability.WRITE_PLMN_LISTS)
        ctx.subscribe('snapshot', self._refresh)
        ctx.subscribe('card', lambda info: self._reset() if info is None else None)
        self._refresh(ctx.snapshot())

    def _reset(self):
        self.table.setRowCount(0)
        self.imsi.clear()

    def _add(self, checked=False, entry=None):
        row = self.table.rowCount()
        self.table.insertRow(row)
        entry = entry or PlmnEntry('001', '01')
        mcc = QTableWidgetItem(entry.mcc)
        mcc.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        mcc.setData(Qt.ItemDataRole.UserRole, sorted(entry.act - set(ACTS)))
        self.table.setItem(row, 0, mcc)
        mnc = QTableWidgetItem(entry.mnc)
        mnc.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, 1, mnc)
        for col, act in enumerate(ACTS, 2):
            check = TechnologyCheck()
            check.setAccessibleName(f'{act.upper()} for network row {row + 1}')
            check.setChecked(act in entry.act)
            check.setEnabled(self.list_type.currentData() != 'ehplmn')
            self.table.setCellWidget(row, col, check)

    def _selected(self):
        self.table.setRowCount(0)
        snapshot = self.ctx.snapshot()
        suffix = {'hplmn': 'EF.HPLMNwAcT', 'oplmn': 'EF.OPLMNwAcT', 'plmn': 'EF.PLMNwAcT', 'ehplmn': 'EF.EHPLMN'}[self.list_type.currentData()]
        value = next((v for p, v in snapshot.files.items() if p.endswith('/' + suffix)), None) if snapshot else None
        if value and not value.error:
            try:
                for entry in plmn_entries(value, with_act=self.list_type.currentData() != 'ehplmn'):
                    self._add(entry=entry)
            except ValueError as exc:
                self.ctx.notify(str(exc), 'warn')
        if self.list_type.currentData() == 'ehplmn':
            state = next((s for s in getattr(self.ctx, 'capability_states', []) if s.capability == Capability.WRITE_EHPLMN), None)
            self.table.setEnabled(bool(state and state.available))
            self.table.setToolTip(state.reason if state else 'Connect a card to check EHPLMN support.')
        else:
            self._card_changed(self.ctx.session().info if self.ctx.session() else None)

    def _refresh(self, snapshot):
        if snapshot:
            imsi_file = snapshot.get('MF/ADF.USIM/EF.IMSI')
            ad_file = snapshot.get('MF/ADF.USIM/EF.AD')
            try:
                imsi = codecs.decode_imsi(imsi_file.raw) if imsi_file and imsi_file.raw else ''
                length = codecs.decode_ad(ad_file.raw) if ad_file and ad_file.raw else None
                if imsi.isdigit() and length in (2, 3):
                    self.imsi.setText('00101' + imsi[3 + length:])
            except ValueError:
                self.imsi.clear()
        self._selected()

    def _queue_list(self):
        kind = self.list_type.currentData()
        if kind == 'ehplmn':
            state = next((s for s in self.ctx.capability_states if s.capability == Capability.WRITE_EHPLMN), None)
            if not state or not state.available:
                self.ctx.notify(state.reason if state else 'EHPLMN is unavailable.', 'warn')
                return
        entries = []
        for row in range(self.table.rowCount()):
            mcc = self.table.item(row, 0).text().strip() if self.table.item(row, 0) else ''
            mnc = self.table.item(row, 1).text().strip() if self.table.item(row, 1) else ''
            if not (mcc.isdecimal() and len(mcc) == 3 and mnc.isdecimal() and len(mnc) in {2, 3}):
                self.ctx.notify(f'Row {row + 1}: use a 3-digit MCC and 2- or 3-digit MNC.', 'warn')
                return
            entries.append((mcc, mnc) if kind == 'ehplmn' else PlmnEntry(mcc, mnc, frozenset(act for col, act in enumerate(ACTS, 2) if self.table.cellWidget(row, col).isChecked()) | frozenset(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole) or [])))
        self.plan('network', 'plan_plmn_lists', **{kind: entries})


def create_page(ctx: AppContext) -> QWidget:
    """Create PLMN editing page."""
    return NetworkPage(ctx)
