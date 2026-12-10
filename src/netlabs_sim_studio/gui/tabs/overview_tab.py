"""Decoded card overview and secret-free reports."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtWidgets import QWidget
import html
import json
import re
from PySide6.QtCore import Qt
from pathlib import Path
from PySide6.QtWidgets import QLabel, QFileDialog, QVBoxLayout, QHBoxLayout, QToolButton, QPlainTextEdit, QSizePolicy
from ..widgets import safe_data, pretty, Chip
from ..presentation import StudioPage as Page, ResponsiveCards, section_card, label, style_property, file_summary, decode_public_file
from netlabs_sim_studio import codecs

TITLE, ORDER = 'Overview', 20


class OverviewPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'Card overview', 'Decoded identity, network and registration state from the latest card read.')
        self.cards = {}
        self.badges = {}
        self.location_chips = {}
        title = self.outer.takeAt(0).widget()
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(title, 1)
        self.export = self.action(header, 'Export report…', self._export)
        self.export.setProperty('variant', 'ghost')
        self.export.setEnabled(ctx.snapshot() is not None)
        self.outer.insertLayout(0, header)
        self.stats = {}
        tiles = ResponsiveCards(minimum_width=160, maximum_columns=5)
        for name in ('IMSI', 'PLMN', 'SPN', 'ADM state', 'Services enabled'):
            frame, content = section_card()
            content.addWidget(label(name, role='stat-label', name='muted'))
            value = Chip('—') if name == 'ADM state' else label('—', role='mono' if name == 'IMSI' else 'stat-value')
            value.setObjectName('summaryValue')
            value.setMinimumHeight(36)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            content.addWidget(value)
            self.stats[name] = value
            tiles.add_card(frame)
        self.body.addWidget(tiles)
        self.sections = ResponsiveCards(minimum_width=290)
        for title in ['Identity', 'Network selection', 'Location state', 'Services summary', 'ISIM', '5G']:
            frame, layout = section_card(title)
            badge = Chip('')
            badge.setObjectName('rejectBadge')
            badge.setProperty('chip', 'danger')
            badge.setWordWrap(True)
            badge.hide()
            layout.addWidget(badge)
            self.badges[title] = badge
            if title == 'Location state':
                self.location_layout = QVBoxLayout()
                self.location_layout.setSpacing(8)
                layout.addLayout(self.location_layout)
            value = QLabel('Read a card to see decoded files.')
            value.setWordWrap(True)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(value)
            self.sections.add_card(frame)
            self.cards[title] = value
        self.body.addWidget(self.sections)
        details = self.panel('File details')
        self.details_toggle = QToolButton()
        self.details_toggle.setText('Show public files and decoded values')
        self.details_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.details_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.details_toggle.setCheckable(True)
        details.addWidget(self.details_toggle)
        self.details_contents = QWidget()
        self.detail_layout = QVBoxLayout()
        self.detail_layout.setContentsMargins(0, 0, 0, 0)
        self.details_contents.setLayout(self.detail_layout)
        details.addWidget(self.details_contents)
        self.details_contents.hide()
        self.details_toggle.toggled.connect(self._toggle_details)
        ctx.subscribe('snapshot', self._refresh)
        ctx.subscribe('card', self._reset)
        ctx.subscribe('adm', self._adm)
        if ctx.snapshot():
            self._refresh(ctx.snapshot())

    def _toggle_details(self, on):
        self.details_toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.details_contents.setVisible(on)

    def _adm(self, status):
        self.stats['ADM state'].setText('Verified' if status.verified else 'Blocked' if status.blocked else 'Not verified')
        style_property(self.stats['ADM state'], 'chip', 'ok' if status.verified else 'danger' if status.blocked else 'neutral')

    def _reset(self, info):
        if info is None:
            self._clear_location()
            for badge in self.badges.values():
                badge.hide()
            for value in self.cards.values():
                value.setText('Read a card to see decoded files.')
                value.setObjectName('')
                value.show()
            self.export.setEnabled(False)
            for stat in self.stats.values():
                stat.setText('—')
            self.details_toggle.setChecked(False)
            while self.detail_layout.count():
                item = self.detail_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

    def _clear_location(self):
        self.location_chips.clear()
        while self.location_layout.count():
            item = self.location_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()

    def _refresh(self, snapshot):
        self._clear_location()
        public = {p.rsplit('/', 1)[-1].removeprefix('EF.'): v for p, v in snapshot.files.items()
                  if not v.secret and not v.error and not p.startswith('MF/ADF.ISIM/')}
        imsi = ''
        mnc_length = None
        try:
            imsi = codecs.decode_imsi(public['IMSI'].raw) if 'IMSI' in public else ''
            mnc_length = codecs.decode_ad(public['AD'].raw) if 'AD' in public else None
            self.stats['SPN'].setText(codecs.decode_spn(public['SPN'].raw)['spn'] if 'SPN' in public else 'Not set')
        except (ValueError, KeyError, TypeError):
            self.stats['SPN'].setText('Unavailable')
        self.stats['IMSI'].setText(imsi or 'Not read')
        self.stats['PLMN'].setText(f'{imsi[:3]} / {imsi[3:3 + mnc_length]}' if imsi and mnc_length in (2, 3) else 'Unknown')
        services = public.get('UST')
        try:
            enabled = sum(byte.bit_count() for byte in bytes.fromhex(services.raw)) if services and services.raw else None
        except ValueError:
            enabled = None
        self.stats['Services enabled'].setText(str(enabled) if enabled is not None else '—')
        self.stats['Services enabled'].setToolTip('Enabled features in the USIM Service Table (UST).')
        self._adm(self.ctx.adm)
        groups = {
            'Identity': ['IMSI', 'ICCID', 'MSISDN', 'SPN', 'AD', 'ACC'],
            'Network selection': ['HPLMNwAcT', 'OPLMNwAcT', 'PLMNwAcT', 'EHPLMN', 'FPLMN'],
            'Location state': ['LOCI', 'PSLOCI', 'EPSLOCI', '5GS3GPPLOCI', '5GSN3GPPLOCI'],
            'Services summary': ['UST', 'IST', 'EST'],
            'ISIM': ['IMPI', 'IMPU', 'DOMAIN', 'P-CSCF', 'PCSCF'],
            '5G': ['SUCI_Calc_Info', 'Routing_Indicator'],
        }
        while self.detail_layout.count():
            item = self.detail_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        for group, names in groups.items():
            values = [v for name in names for p, v in snapshot.files.items()
                      if p.rsplit('/', 1)[-1] == 'EF.' + name and not v.secret and not v.error
                      and not (group == 'Identity' and p.startswith('MF/ADF.ISIM/'))]
            rows = []
            reject = False
            for value in values:
                name = value.path.rsplit('/', 1)[-1].removeprefix('EF.')
                try:
                    summary = file_summary(value)
                    if group == 'Services summary':
                        summary = summary.split('\n', 1)[0]
                except (ValueError, KeyError, TypeError):
                    summary = 'Cannot decode · open Details to inspect the file'
                rejected = group == 'Location state' and 'not allowed' in summary.lower()
                reject |= rejected
                if group == 'Location state':
                    rows.append(f'<b>{html.escape(name)}</b>&nbsp;&nbsp;{html.escape(summary)}')
                    row = QWidget()
                    line = QHBoxLayout(row)
                    line.setContentsMargins(0, 0, 0, 0)
                    label = QLabel({'5GS3GPPLOCI': '5GS · 3GPP', '5GSN3GPPLOCI': '5GS · non-3GPP'}.get(name, name))
                    label.setToolTip(value.path)
                    line.addWidget(label)
                    line.addStretch()
                    chip = Chip(summary.lower() if summary in ('Updated', 'Not updated') else summary)
                    chip.setObjectName('rejectBadge' if rejected else 'updatedBadge' if summary == 'Updated' else 'notUpdatedBadge')
                    chip.setProperty('chip', 'danger' if rejected else 'ok' if summary == 'Updated' else 'neutral')
                    chip.setWordWrap(True)
                    label.setToolTip({'LOCI': 'Last circuit-switched registration state.', 'PSLOCI': 'Last packet-data registration state.', 'EPSLOCI': 'Last LTE registration state.'}.get(name, 'Last 5G registration state.') + '\n' + value.path)
                    line.addWidget(chip)
                    self.location_chips[name] = chip
                    self.location_layout.addWidget(row)
                else:
                    # Qt rich text needs break opportunities inside long IMS identities.
                    display = re.sub(r'([@./])', lambda match: match[0] + '\u200b', summary)
                    title = {'HPLMNwAcT': 'Home networks', 'OPLMNwAcT': 'Operator preferred', 'PLMNwAcT': 'User preferred',
                             'EHPLMN': 'Equivalent home', 'FPLMN': 'Forbidden networks', 'DOMAIN': 'Domain',
                             'SUCI_Calc_Info': 'Identity protection', 'Routing_Indicator': 'Routing indicator'}.get(name, name)
                    rows.append(f'<b>{html.escape(title)}</b>&nbsp;&nbsp;{html.escape(display).replace(chr(10), "<br>")}')
            if not rows:
                rows = [('No 5G identity-protection files. The phone sends an unconcealed subscriber identity (null-scheme SUCI).' if group == '5G'
                         else 'This card has no IMS application for voice and multimedia services.' if group == 'ISIM' else 'No readable files in this section.')]
            label = self.cards[group]
            label.setText('<br><br>'.join(rows))
            label.setVisible(group != 'Location state' or not values)
            label.setToolTip('Location status: updated, not updated, roaming not allowed, or location area (LA) not allowed.' if group == 'Location state' else group + ' · expand file Details below for raw bytes and full decode.')
            explanations = {
                'Identity': 'IMSI identifies the subscriber; ICCID identifies the card; MSISDN is its stored phone number. SPN is the provider name. AD gives the network-code length; ACC lists permitted access classes.',
                'Network selection': 'PLMN means a mobile network’s country and operator codes. The lists control which networks and radio technologies the phone tries.',
                'Services summary': 'UST advertises USIM features; IST advertises IMS features; EST records enabled USIM features.',
                'ISIM': 'IMS supports voice and multimedia. IMPI is the private subscriber identity; IMPU is a public address. P-CSCF is the first IMS server contacted by the phone.',
                '5G': 'SUCI conceals the subscriber identity using a home-network public key. The routing indicator helps the home network find its authentication service.',
            }
            if group in explanations:
                label.setToolTip(explanations[group] + '\nExpand File details for the full public decode.')
            self.badges[group].setText('Registration rejected')
            self.badges[group].setVisible(reject)
        for path, value in snapshot.files.items():
            if value.secret:
                continue
            toggle = QToolButton()
            toggle.setText(path)
            toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            toggle.setArrowType(Qt.ArrowType.RightArrow)
            toggle.setCheckable(True)
            detail = QPlainTextEdit()
            detail.setReadOnly(True)
            detail.setProperty('hex', True)
            detail.setMaximumHeight(230)
            try:
                decoded = decode_public_file(value) if not value.error else value.error
            except Exception:
                decoded = 'Cannot decode this file.'
            detail.setPlainText(pretty({'raw': value.raw, 'records': value.records, 'decoded': decoded,
                                        'access': value.access, 'error': value.error}))
            detail.hide()
            def expand(on, button=toggle, editor=detail):
                button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
                editor.setVisible(on)
            toggle.toggled.connect(expand)
            self.detail_layout.addWidget(toggle)
            self.detail_layout.addWidget(detail)
        self.export.setEnabled(True)

    def _export(self):
        snapshot = self.ctx.snapshot()
        if snapshot is None:
            return
        filename, selected = QFileDialog.getSaveFileName(self, 'Export secret-free report', f'card-{snapshot.iccid}.json', 'JSON (*.json);;HTML (*.html)')
        if not filename:
            return
        data = safe_data(snapshot)
        # Exclude secret files entirely, even masked metadata.
        data['files'] = {path: value for path, value in data['files'].items() if not value.get('secret')}
        content = json.dumps(data, indent=2, ensure_ascii=False)
        if filename.endswith('.html') or selected.startswith('HTML'):
            content = '<!doctype html><html><meta charset="utf-8"><title>netLabs!UG card report</title><h1>netLabs!UG SIM Studio</h1><pre>' + html.escape(content) + '</pre></html>'
        try:
            Path(filename).write_text(content)
        except OSError as exc:
            self.ctx.notify(f'Cannot export report: {exc}', 'error')


def create_page(ctx: AppContext) -> QWidget:
    """Create decoded overview."""
    return OverviewPage(ctx)
