"""One-shot AKA self-test with session-only, secret-free history."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtWidgets import QWidget
import importlib
from PySide6.QtWidgets import QLabel, QPushButton, QComboBox, QSpinBox, QTableWidget, QTableWidgetItem, QHeaderView
from netlabs_sim_studio.api import Capability
from ..widgets import field, Chip, FormLayout as QFormLayout
from ..presentation import StudioPage as Page, ResponsiveCards, section_card, label, style_property

TITLE, ORDER = 'AKA test', 60


class AkaPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'AKA test', 'Compare the card response with a locally generated authentication vector. A test may advance the card’s sequence number.')
        columns = ResponsiveCards(minimum_width=440, maximum_columns=2)
        input_card, panel = section_card('Test inputs')
        columns.add_card(input_card)
        self.body.addWidget(columns)
        form = QFormLayout()
        self.vector_form = form
        form.setSpacing(12)
        panel.addLayout(form)
        self.algorithm = QComboBox()
        for title, key in [('Milenage', 'milenage'), ('XOR (test algorithm)', 'xor'), ('TUAK', 'tuak')]:
            self.algorithm.addItem(title, key)
        self.algorithm.setToolTip('Authentication and Key Agreement (AKA) verifies that the card and core have matching credentials.')
        form.addRow('Algorithm', self.algorithm)
        self.res = QComboBox()
        self.res.setToolTip('Response length: the number of bits compared with the card’s answer.')
        form.addRow('RES length (bits)', self.res)
        self.iterations = QSpinBox()
        self.iterations.setRange(1, 255)
        form.addRow('TUAK Keccak iterations', self.iterations)
        self.key_size = QComboBox()
        self.key_size.addItems(['128', '256'])
        form.addRow('TUAK CK / IK size (bits)', self.key_size)
        self.k = field(form, 'K (hex)', secret=True, hex=True)
        self.opc = field(form, 'OPc (hex)', secret=True, hex=True)
        self.opc.setToolTip('OPc is 16 bytes for Milenage; TOPc is 32 bytes for TUAK. XOR uses no operator parameter.')
        self.algorithm.currentIndexChanged.connect(self._algorithm)
        self._algorithm()
        self.milenage_constants = {}
        self.current_config = QLabel('Standard algorithm parameters. Verify ADM to load the card’s current settings.')
        self.current_config.setWordWrap(True)
        self.current_config.setObjectName('muted')
        self.current_config.setProperty('role', 'help')
        panel.addWidget(self.current_config)
        self.sqn = field(form, 'SQN', '0', hex=True, tip='Sequence number used by the core to prevent replay. Enter an integer or a value starting with 0x.')
        self.amf = field(form, 'AMF (hex)', '8000', hex=True, tip='Authentication Management Field: two bytes. This is not the 5G core AMF service.')
        self.fill = QPushButton('Fill from vault')
        self.fill.setProperty('variant', 'secondary')
        self.fill.clicked.connect(self._fill)
        panel.addWidget(self.fill)
        self.test = self.action(panel, 'Run AKA test once', self._test, Capability.AUTHENTICATE, primary=True)
        self.result_card, result = section_card('Test result')
        columns.add_card(self.result_card)
        result.addWidget(label('AUTHENTICATION & KEY AGREEMENT', role='eyebrow', name='muted'))
        self.result = Chip('Ready to test', '')
        self.result.setObjectName('section')
        self.result.setProperty('role', 'stat-value')
        self.result.setWordWrap(True)
        result.addWidget(self.result)
        self.explanation = QLabel()
        self.explanation.setWordWrap(True)
        self.explanation.setText('Enter credentials that match the card, then run one test. Results and sequence-number recovery appear here.')
        self.explanation.setProperty('role', 'help')
        result.addWidget(self.explanation)
        self.recovered_label = label('Recovered sequence number', role='stat-label', name='muted')
        self.recovered_sqn = label('', role='stat-value')
        self.recovered_sqn.setProperty('hex', True)
        self.recovered_sqn.setObjectName('vaultStatus')
        result.addWidget(self.recovered_label)
        result.addWidget(self.recovered_sqn)
        self.recovered_label.hide()
        self.recovered_sqn.hide()
        history = self.panel('Session history')
        self.history_empty = label('No tests in this session. Run an AKA test to record the result here.', role='help', name='muted')
        history.addWidget(self.history_empty)
        self.history = QTableWidget(0, 4)
        self.history.setHorizontalHeaderLabels(['Result', 'Algorithm', 'SQN', 'Details'])
        self.history.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.history.horizontalHeader().setStretchLastSection(True)
        self.history.verticalHeader().hide()
        self.history.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.history.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.history.setMinimumHeight(160)
        self.history.setMaximumHeight(240)
        history.addWidget(self.history)
        ctx.subscribe('card', self._reset)
        ctx.subscribe('auth-config', self._config)
        ctx.subscribe('vault', lambda _: self._vault())
        self._vault()

    def _result_state(self, ok):
        self.result.setText('PASS' if ok else 'FAIL')
        self.result.setObjectName('pass' if ok else 'fail')
        style_property(self.result, 'chip', 'ok' if ok else 'danger')
        style_property(self.result_card, 'tone', 'info' if ok else 'danger')

    def _algorithm(self, *_):
        algorithm = self.algorithm.currentData()
        self.res.clear()
        sizes = {'milenage': (64, 32), 'xor': (128, 32), 'tuak': (64, 32, 128, 256)}[algorithm]
        for size in sizes:
            self.res.addItem(str(size), size)
        self.opc.setEnabled(algorithm != 'xor')
        self.iterations.setEnabled(algorithm == 'tuak')
        self.key_size.setEnabled(algorithm == 'tuak')
        self.vector_form.setRowVisible(self.iterations, algorithm == 'tuak')
        self.vector_form.setRowVisible(self.key_size, algorithm == 'tuak')

    def _config(self, config):
        self.milenage_constants = config.get('milenage_constants', {})
        self.current_config.setText('Using the card’s current algorithm parameters, loaded after ADM verification.')
        index = self.algorithm.findData(config['algorithm'])
        if index >= 0:
            self.algorithm.setCurrentIndex(index)
            self.res.setCurrentIndex(max(0, self.res.findData(config['res_len'])))
            self.iterations.setValue(config.get('iterations', 1))
            if config.get('tuak_cfg'):
                self.key_size.setCurrentText(str(config['tuak_cfg']['ck_and_ik_size']))

    def _vault(self):
        self.fill.setEnabled(self.ctx.vault().unlocked and self.ctx.session() is not None)

    def _reset(self, info):
        if info is None:
            self.milenage_constants = {}
            self.current_config.setText('Standard algorithm parameters. Verify ADM to load the card’s current settings.')
            self.iterations.setValue(1)
            self.key_size.setCurrentText('128')
            self.algorithm.setCurrentIndex(0)
            self.history.setRowCount(0)
            self.history_empty.show()
            self.k.clear()
            self.opc.clear()
            self.result.setText('Ready to test')
            self.result.setObjectName('section')
            style_property(self.result, 'chip', '')
            style_property(self.result_card, 'tone', '')
            self.recovered_label.hide()
            self.recovered_sqn.hide()
            self.recovered_sqn.clear()
            self.explanation.setText('Enter credentials that match the card, then run one test. Results and sequence-number recovery appear here.')
        self._vault()

    def _fill(self):
        try:
            value = self.ctx.vault().get(self.ctx.session().info.iccid)
            if value:
                self.k.setText(value.ki or '')
                self.opc.setText(value.opc or '')
                self.algorithm.setCurrentIndex(max(0, self.algorithm.findData(value.algorithm)))
        except Exception:
            self.ctx.notify('Unlock the vault before loading credentials.', 'warn')

    def _test(self):
        session = self.ctx.session()
        if session is None:
            return
        try:
            sqn_text = self.sqn.text().strip()
            sqn = int(sqn_text, 16 if sqn_text.lower().startswith('0x') else 10)
            algorithm = self.algorithm.currentData()
            k, opc, amf = self.k.text().strip(), self.opc.text().strip(), self.amf.text().strip()
            if (len(bytes.fromhex(k)) not in ((16, 32) if algorithm == 'tuak' else (16,))
                    or (algorithm != 'xor' and len(bytes.fromhex(opc)) != (32 if algorithm == 'tuak' else 16))
                    or len(bytes.fromhex(amf)) != 2 or not 0 <= sqn < 2**48):
                raise ValueError()
        except ValueError:
            self.ctx.notify('Check key sizes for the selected algorithm, the 2-byte AMF and the unsigned 48-bit SQN.', 'warn')
            return
        params = {'res_len': self.res.currentData()}
        if algorithm == 'milenage':
            params.update(self.milenage_constants)
        if algorithm == 'tuak':
            params.update(iterations=self.iterations.value(), ck_len=int(self.key_size.currentText()), ik_len=int(self.key_size.currentText()))
        sync_params = ({'iterations': params['iterations']} if algorithm == 'tuak'
                       else dict(self.milenage_constants) if algorithm == 'milenage' else {})
        operator = {} if algorithm == 'xor' else {'opc': opc}
        self.test.setEnabled(False)
        def run():
            aka = importlib.import_module('netlabs_sim_studio.crypto.aka')
            vector = aka.generate_vector(k=k, **operator, sqn=sqn, amf=amf, algorithm=algorithm, **params)
            as_bytes = lambda value: value if isinstance(value, bytes) else bytes.fromhex(value)
            response = session.authenticate(as_bytes(vector.rand), as_bytes(vector.autn))
            checked = aka.check(vector, response)
            recovered = aka.resync_sqn(k, operator.get('opc'), vector.rand, response.auts, algorithm=algorithm, **sync_params) if response.kind == 'sync_failure' and response.auts else None
            # Do not send vector/CK/IK or arbitrary crypto details back into UI history.
            return checked.ok, checked.kind, recovered
        def done(result):
            if self.ctx.session() is not session:
                return
            ok, kind, recovered = result
            self._result_state(ok)
            explanation = f'Synchronization failure: set the core’s SQN to {recovered} (then advance it for the next vector).' if recovered is not None else ('Card response matches the expected result.' if ok else f'Authentication failed: {kind}. Check the key, OPc, algorithm and SQN in the core.')
            self.explanation.setText(explanation)
            self.recovered_sqn.setText(str(recovered) if recovered is not None else '')
            self.recovered_label.setVisible(recovered is not None)
            self.recovered_sqn.setVisible(recovered is not None)
            self.history.insertRow(0)
            self.history_empty.hide()
            outcome = {'success': 'Response matched', 'sync_failure': 'Sequence number out of sync', 'mac_failure': 'Authentication code did not match'}.get(kind, kind.replace('_', ' ').capitalize())
            for col, value in enumerate(('PASS' if ok else 'FAIL', algorithm.upper() if algorithm == 'xor' else algorithm.capitalize(), str(sqn), outcome)):
                self.history.setItem(0, col, QTableWidgetItem(value))
            self.history.resizeRowsToContents()
            self._card_changed(session.info)
        def failed(exc):
            self._result_state(False)
            self.recovered_label.hide()
            self.recovered_sqn.hide()
            self.explanation.setText('The test could not complete. Check credentials, crypto package availability and card state.')
            self._card_changed(self.ctx.session().info if self.ctx.session() else None)
        self.ctx.run(run, done, failed, 'Testing AKA once…')


def create_page(ctx: AppContext) -> QWidget:
    """Create AKA tester."""
    return AkaPage(ctx)
