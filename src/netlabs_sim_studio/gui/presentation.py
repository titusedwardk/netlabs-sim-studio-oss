"""Human summaries decoded from file bytes, independent of transport decoder shapes."""
from __future__ import annotations

from typing import Any
from netlabs_sim_studio import codecs as c
from netlabs_sim_studio.api import FileValue, PlmnEntry
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QVBoxLayout, QWidget, QSizePolicy
from .widgets import Page


def style_property(widget, name: str, value) -> None:
    """Refresh a semantic style when a card's live state changes."""
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def label(text: str = '', *, role: str = '', name: str = '', wrap: bool = True) -> QLabel:
    """A theme-owned label with consistent wrapping and semantic typography."""
    result = QLabel(text)
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setWordWrap(wrap)
    result.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
    result.setMinimumWidth(0)
    if role:
        result.setProperty('role', role)
        if role == 'mono':
            result.setProperty('hex', True)  # Compatibility with the current theme.
    if name:
        result.setObjectName(name)
    return result


def section_card(title: str = '', *, tone: str = ''):
    """Return a section frame and its consistently spaced contents."""
    frame = QFrame()
    frame.setObjectName('panel')
    frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
    if tone:
        frame.setProperty('tone', tone)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(20, 20, 20, 20)
    layout.setSpacing(12)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    if title:
        layout.addWidget(label(title, name='section'))
    return frame, layout


class StudioPage(Page):
    """Presentation-only additions to the shared capability-gated page."""
    def __init__(self, *args, **kwargs):
        self._field_help = {}
        super().__init__(*args, **kwargs)
        self.body.setSpacing(12)

    def gate(self, widget, capability, layout):
        self._field_help[widget] = widget.toolTip()
        super().gate(widget, capability, layout)

    def _card_changed(self, info):
        super()._card_changed(info)
        for widget, tip in self._field_help.items():
            if widget.isEnabledTo(self) and tip:
                widget.setToolTip(tip)

    def panel(self, title: str):
        frame, layout = section_card(title)
        self.body.addWidget(frame)
        return layout

    def action(self, *args, primary=False, **kwargs):
        button = super().action(*args, primary=primary, **kwargs)
        button.setProperty('variant', 'primary' if primary else 'secondary')
        if primary:
            button.setProperty('primary', True)
        return button


class ResponsiveCards(QWidget):
    """Reflow summary cards without introducing horizontal scrolling."""
    def __init__(self, *, minimum_width=290, maximum_columns=3):
        super().__init__()
        self.minimum_width = minimum_width
        self.maximum_columns = maximum_columns
        self.cards = []
        self.columns = 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(12)

    def add_card(self, card):
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.cards.append(card)
        self._arrange()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self):
        columns = max(1, min(self.maximum_columns, (self.width() + 12) // (self.minimum_width + 12)))
        self.columns = columns
        for col in range(self.maximum_columns):
            self.grid.setColumnStretch(col, 1 if col < columns else 0)
        for n, card in enumerate(self.cards):
            self.grid.addWidget(card, n // columns, n % columns)


ACT_LABELS = (('ngran', '5G NG-RAN'), ('eutran', '4G E-UTRAN'), ('utran', '3G UTRAN'), ('gsm', '2G GSM'))
LOCATION_STATES = {0: 'Updated', 1: 'Not updated', 2: 'Roaming not allowed', 3: 'LA not allowed'}


def plmn_entries(value: FileValue, *, with_act: bool = True) -> list[PlmnEntry]:
    """Decode used entries from transparent or record-based PLMN files."""
    size = 10 if with_act else 6
    chunks = value.records if value.records is not None else [value.raw or '']
    result = []
    for raw in chunks:
        for offset in range(0, len(raw), size):
            entry = raw[offset:offset + size]
            if len(entry) != size:
                raise ValueError('The PLMN file ends with an incomplete entry.')
            if with_act:
                decoded = c.decode_plmn_act(entry)
            else:
                pair = c.decode_plmn(entry)
                decoded = PlmnEntry(*pair, frozenset()) if pair else None
            if decoded:
                result.append(decoded)
    return result


def decode_public_file(value: FileValue) -> Any:
    """Decode public data using codecs; static pySim definitions cover other files."""
    if value.secret:
        return '**'
    name = value.path.rsplit('/', 1)[-1].removeprefix('EF.')
    raw = value.raw or ''
    if name in ('HPLMNwAcT', 'OPLMNwAcT', 'PLMNwAcT', 'EHPLMN', 'FPLMN'):
        return plmn_entries(value, with_act=name.endswith('wAcT'))
    functions = {'IMSI': c.decode_imsi, 'AD': c.decode_ad, 'ACC': c.decode_acc,
                 'SPN': c.decode_spn, 'MSISDN': c.decode_msisdn, 'IMPI': c.decode_impi,
                 'IMPU': c.decode_impu, 'DOMAIN': c.decode_domain, 'PCSCF': c.decode_pcscf,
                 'P-CSCF': c.decode_pcscf, 'SUCI_Calc_Info': c.decode_suci_calc_info,
                 'Routing_Indicator': c.decode_routing_indicator}
    if name == 'ICCID':
        from pySim.utils import dec_iccid
        return dec_iccid(raw)
    if name in functions:
        decode = functions[name]
        return [decode(r) for r in value.records if r and set(r.lower()) != {'f'}] if value.records is not None else decode(raw)
    if name in ('UST', 'IST', 'EST'):
        data = bytes.fromhex(raw)
        names = c.service_names(name)
        return {n: names.get(n, 'Reserved') for n in range(1, len(data) * 8 + 1)
                if data[(n - 1) // 8] & (1 << ((n - 1) % 8))}
    from netlabs_sim_studio.engine.catalog import decode
    return [decode(value.path, r, i) for i, r in enumerate(value.records, 1)] if value.records is not None else decode(value.path, raw)


def file_summary(value: FileValue) -> str:
    """Return a concise operator-facing summary, retaining decode failures as errors."""
    if value.error:
        return 'Unavailable · ' + value.error
    if value.secret:
        return 'Present · secret content withheld'
    name = value.path.rsplit('/', 1)[-1].removeprefix('EF.')
    if name in ('LOCI', 'PSLOCI', 'EPSLOCI', '5GS3GPPLOCI', '5GSN3GPPLOCI') and value.raw:
        return LOCATION_STATES.get(int(value.raw[-2:], 16) & 7, 'Unknown state')
    data = decode_public_file(value)
    if name == 'AD':
        return f'{data} digits' if data else 'MNC length unknown'
    if name == 'ACC':
        return ', '.join(str(n) for n in sorted(data)) or 'None enabled'
    if name == 'SPN':
        return (f'{data["spn"]} · ' + ('show on home network' if data['show_in_hplmn'] else 'hide on home network')
                + ' · ' + ('hide on other networks' if data['hide_in_oplmn'] else 'show on other networks'))
    if name == 'MSISDN':
        return (', '.join(d['number'] for d in data) if isinstance(data, list) else data['number']) or 'Not set'
    if name in ('UST', 'IST', 'EST'):
        named = [label for n, label in data.items() if n in (2, 17, 20, 21, 33, 35, 43, 71, 122, 123, 124, 125)]
        return f'{len(data)} of {len(value.raw or "") * 4} enabled' + ('\n' + ' · '.join(named) if named else '')
    if name in ('HPLMNwAcT', 'OPLMNwAcT', 'PLMNwAcT', 'EHPLMN', 'FPLMN'):
        return '\n'.join(f'{e.mcc} / {e.mnc}' + (' · ' + ' · '.join(label for act, label in ACT_LABELS if act in e.act) if e.act else '') for e in data) or 'No networks listed'
    if name == 'SUCI_Calc_Info':
        schemes = data.get('prot_scheme_id_list', [])
        keys = data.get('hnet_pubkey_list', [])
        return f'{len(schemes)} protection scheme(s) · {len(keys)} home-network public key(s)'
    if isinstance(data, list):
        return '\n'.join(str(item) for item in data) or 'Empty'
    return str(data)
