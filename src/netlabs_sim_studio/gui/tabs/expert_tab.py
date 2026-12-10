"""Read-only file inspector, APDU console and masked live log."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext, AdmStatus
from PySide6.QtWidgets import QWidget, QSizePolicy

from pathlib import Path
from datetime import datetime
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QTreeWidget, QTreeWidgetItem, QPlainTextEdit, QLineEdit, QLabel, QFileDialog, QApplication, QPushButton, QInputDialog, QSplitter, QStackedWidget, QFrame
from ..widgets import Page, pretty

TITLE, ORDER = 'Expert', 140
READ_ONLY_INS = {0xA4, 0xB0, 0xB2, 0xC0, 0xCA, 0xF2}


def masked_log(entry) -> str:
    """Keep public traffic readable; independently hide flagged credential payloads."""
    command = entry.command.replace(' ', '')
    credential = command[2:4].lower() in {'20', '24', '26', '28', '2c', '82', '88'}
    masked = entry.masked or credential
    if masked:
        command = command[:10] + ('**' if len(command) > 10 else '')
    def spaced(value):
        return ' '.join(value[i:i + 2].upper() for i in range(0, len(value), 2))
    command = spaced(command)
    response = '**' if masked and entry.response else spaced(entry.response)
    stamp = datetime.fromtimestamp(entry.ts).strftime('%H:%M:%S.%f')[:-3]
    # SW meanings are supplied by the engine; free-form entry notes are never shown.
    return f'{stamp}  {command} → {response + " · " if response else ""}{entry.sw.upper()} · {entry.sw_text}'


class ExpertPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'Expert tools', 'Inspect files, send APDUs once, and trace masked traffic. Unlock unrestricted mode only when you need direct command control.')
        self.unrestricted = False
        self.body.setSpacing(12)
        banner = self.panel('Read-only mode · locked')
        self.mode_banner = banner.parentWidget()
        self.mode_banner.setProperty('tone', 'info')
        self.mode_title = banner.itemAt(0).widget()
        self.mode_hint = QLabel('The console accepts read-only commands. Unlocking unrestricted mode requires an explicit session confirmation.')
        self.mode_hint.setWordWrap(True)
        self.mode_hint.setProperty('role', 'help')
        banner.addWidget(self.mode_hint)
        self.workspace = QSplitter(Qt.Orientation.Horizontal)
        self.workspace.setHandleWidth(12)
        self.workspace.setChildrenCollapsible(False)
        self.workspace.setMinimumHeight(460)
        self.body.addWidget(self.workspace)

        def pane(title):
            layout = self.panel(title)
            layout.parentWidget().setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.workspace.addWidget(layout.parentWidget())
            return layout

        files = pane('Card file tree')
        self.action(files, 'Refresh file tree', self._tree).setProperty('variant', 'ghost')
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['File / directory'])
        self.tree.setMinimumWidth(190)
        self.tree.itemSelectionChanged.connect(self._select)
        files.addWidget(self.tree, 1)
        inspect = pane('File inspector')
        self.file_tabs = QStackedWidget()
        tab_actions = QHBoxLayout()
        tab_actions.setSpacing(4)
        self.inspect_buttons = []
        inspect.addLayout(tab_actions)
        self.file = QPlainTextEdit()
        self.raw = QPlainTextEdit()
        self.access = QPlainTextEdit()
        for title, editor in [('Decoded', self.file), ('Raw hex', self.raw), ('Access', self.access)]:
            editor.setReadOnly(True)
            editor.setProperty('hex', True)
            editor.setMinimumWidth(220)
            index = self.file_tabs.addWidget(editor)
            button = QPushButton(title)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, index=index: self._inspect_tab(index))
            tab_actions.addWidget(button)
            self.inspect_buttons.append(button)
        self.file.setPlaceholderText('Select an EF to inspect its decode. Secret content stays masked.')
        self.raw.setPlaceholderText('Public file bytes appear here. Secret content stays masked.')
        self.access.setPlaceholderText('Select an EF to inspect its access rules.')
        inspect.addWidget(self.file_tabs, 1)
        self._inspect_tab(0)
        console = pane('Read-only APDU console')
        self.console_heading = console.itemAt(0).widget()
        info = QLabel('SELECT, READ BINARY, READ RECORD, GET RESPONSE and STATUS are allowed. Authentication, VERIFY and writes use their dedicated workflows. Public traffic is visible; credentials, secret files and unclassified raw reads stay masked.')
        info.setWordWrap(True)
        info.setProperty('role', 'help')
        self.console_info = info
        self.safe_console_text = 'Read-only commands only. Public traffic is visible; credentials stay masked.'
        info.setToolTip(info.text())
        info.setText(self.safe_console_text)
        console.addWidget(info)
        self.command = QLineEdit()
        self.command.setProperty('hex', True)
        self.command.setPlaceholderText('00 A4 00 04 02 3F 00')
        self.command.setAccessibleName('Raw read-only APDU')
        console.addWidget(self.command)
        self.send_button = self.action(console, 'Send read-only APDU', self._send, primary=True)
        self.send_button.setProperty('variant', 'primary')
        actions = QHBoxLayout()
        self.unlock_button = self.action(actions, 'Unlock unrestricted…', self._unlock)
        self.unlock_button.setProperty('variant', 'danger')
        self.lock_button = self.action(actions, 'Lock mode', lambda: self._set_unrestricted(False))
        self.lock_button.setProperty('variant', 'secondary')
        header = QHBoxLayout()
        banner.removeWidget(self.mode_title)
        header.addWidget(self.mode_title, 1)
        header.addLayout(actions)
        banner.insertLayout(0, header)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setProperty('hex', True)
        self.console.setPlaceholderText('Each command is sent once. Credentials and secret-file contents stay masked.')
        self.console.setMaximumHeight(64)
        console.addWidget(self.console)
        log_title = QLabel('Live log')
        log_title.setObjectName('section')
        log_actions = QHBoxLayout()
        log_actions.addWidget(log_title, 1)
        console.addLayout(log_actions)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText('Filter by header, status or meaning')
        self.filter.textChanged.connect(self._render_log)
        console.addWidget(self.filter)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setProperty('hex', True)
        self.log.setMinimumHeight(100)
        console.addWidget(self.log, 1)
        actions = log_actions
        self.action(actions, 'Copy log', self._copy_log).setProperty('variant', 'ghost')
        self.action(actions, 'Export log…', self._export).setProperty('variant', 'ghost')
        self.workspace.setSizes([240, 320, 470])
        shell = self.panel('pySim-shell')
        self.shell_reader = None
        actions = QHBoxLayout()
        hint = QLabel('Continue in a terminal with the reader released from SIM Studio.')
        hint.setWordWrap(True)
        hint.setObjectName('muted')
        actions.addWidget(hint, 1)
        self.launch_shell = self.action(actions, 'Launch pySim-shell…', self._launch_shell)
        self.launch_shell.setProperty('variant', 'secondary')
        self.reconnect_button = self.action(actions, 'Reconnect', self._reconnect)
        self.reconnect_button.setProperty('variant', 'secondary')
        self.reconnect_button.setEnabled(False)
        shell.addLayout(actions)
        for frame in self.findChildren(QFrame, 'panel'):
            frame.layout().setContentsMargins(20, 20, 20, 20)
            frame.layout().setSpacing(12)
        self.entries = []
        self.log_timer = QTimer(self)
        self.log_timer.setSingleShot(True)
        self.log_timer.setInterval(25)
        self.log_timer.timeout.connect(self._render_log)
        self._unsubscribe = None
        ctx.subscribe('card', self._card)
        ctx.subscribe('snapshot', lambda _: self._tree())
        ctx.subscribe('gui-apdu', self._entry)
        if ctx.session():
            self._card(ctx.session().info)

    def _inspect_tab(self, index):
        self.file_tabs.setCurrentIndex(index)
        for current, button in enumerate(self.inspect_buttons):
            button.setChecked(current == index)
            button.setProperty('variant', 'primary' if current == index else 'ghost')
            button.setProperty('primary', current == index)
            button.style().unpolish(button)
            button.style().polish(button)

    def _card(self, info):
        self.log_timer.stop()
        self._set_unrestricted(False)
        self.launch_shell.setEnabled(bool(info and not self.ctx.session().__class__.__module__.endswith('.engine.fake')))
        self.launch_shell.setToolTip('pySim-shell requires a real reader session; disabled for simulated cards.' if info and not self.launch_shell.isEnabled() else 'Closes the app session before opening the reader in your terminal.')
        if self._unsubscribe:
            self.ctx.run(self._unsubscribe)
            self._unsubscribe = None
        self.tree.clear()
        self.file.clear()
        self.raw.clear()
        self.access.clear()
        self.entries.clear()
        self.log.clear()
        self.console.clear()
        self.command.clear()
        session = self.ctx.session()
        if session:
            def subscribe():
                return session.apdu_log(), session.subscribe_apdu(lambda entry: self.ctx.incoming.emit('gui-apdu', (session, entry)))
            def done(result):
                entries, unsubscribe = result
                if self.ctx.session() is not session:
                    self.ctx.run(unsubscribe)
                    return
                self._unsubscribe = unsubscribe
                self.entries = [masked_log(entry) for entry in entries][-2000:]
                self._render_log()
            self.ctx.run(subscribe, done, busy_text='Starting masked APDU trace…')

    def _entry(self, payload):
        session, entry = payload
        if self.ctx.session() is session:
            self.entries.append(masked_log(entry))
            self.entries = self.entries[-2000:]
            if not self.log_timer.isActive():
                self.log_timer.start()

    def _render_log(self, *_):
        self.log_timer.stop()
        query = self.filter.text().lower()
        self.log.setPlainText('\n'.join(line for line in self.entries if query in line.lower()))
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def _tree(self):
        session = self.ctx.session()
        if session is None:
            return
        def done(paths):
            if self.ctx.session() is not session:
                return
            self.tree.clear()
            nodes = {}
            for path in paths:
                parent = None
                prefix = ''
                for part in path.split('/'):
                    prefix = prefix + '/' + part if prefix else part
                    if prefix not in nodes:
                        item = QTreeWidgetItem([part])
                        item.setData(0, Qt.ItemDataRole.UserRole, prefix)
                        if parent:
                            parent.addChild(item)
                        else:
                            self.tree.addTopLevelItem(item)
                        nodes[prefix] = item
                    parent = nodes[prefix]
            self.tree.expandToDepth(1)
        self.ctx.run(session.list_tree, done, busy_text='Listing card files…')

    def _select(self):
        item = self.tree.currentItem()
        session = self.ctx.session()
        if not item or not session:
            return
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not path.split('/')[-1].startswith('EF.'):
            return
        def done(value):
            if self.ctx.session() is session:
                self.file.setPlainText(pretty({'path': value.path, 'structure': value.structure, 'decoded': value.decoded, 'status': value.sw, 'error': value.error, 'secret': value.secret}))
                self.raw.setPlainText('**' if value.secret else value.raw or '\n'.join(value.records or []) or value.error or 'No raw content')
                self.access.setPlainText(pretty(value.access or {}))
        self.ctx.run(lambda: session.read_file(path), done, busy_text='Reading selected file…')

    def _send(self):
        session = self.ctx.session()
        if not session:
            return
        try:
            data = bytes.fromhex(self.command.text())
            if len(data) < 4 or len(data) > (65544 if self.unrestricted else 261):
                raise ValueError()
            # Interindustry CLA only; no command chaining, secure messaging or vendor escape.
            if not self.unrestricted and (data[0] != 0 or data[1] not in READ_ONLY_INS):
                self.ctx.notify('This console permits read-only interindustry commands. Use the dedicated workflow for VERIFY, authentication and writes.', 'warn')
                return
        except ValueError:
            self.ctx.notify('Enter a complete hexadecimal APDU (4–261 bytes).', 'warn')
            return
        command = data.hex()
        self.command.clear()
        def done(payload):
            if self.ctx.session() is session:
                result, entry = payload
                if entry is not None:
                    self.console.appendPlainText(masked_log(entry))
                    return
                _, sw = result
                meaning = {'9000': 'Success', '6982': 'Security status not satisfied', '6a82': 'File not found', '6d00': 'Instruction not supported', '6700': 'Wrong length'}.get(sw.lower(), 'See the masked APDU log for engine status decoding')
                self.console.appendPlainText(f'{command[:8].upper()} ** → ** · SW {sw.upper()} · {meaning}')
        mutating = self.unrestricted and not (data[0] == 0 and data[1] in {0xa4, 0xb0, 0xb1, 0xb2, 0xb3, 0xc0, 0xca, 0xcb, 0xf2})
        if mutating:
            # Invalidate UI security caches without a SELECT/status query: the
            # operator's file selection must survive between raw commands.
            self.ctx.adm = AdmStatus(False, None)
            self.ctx.emit('adm', self.ctx.adm)
        unrestricted = self.unrestricted
        def send():
            # Capture this operation's already-redacted trace without copying the
            # session's entire history for every console command.
            entries = []
            unsubscribe = session.subscribe_apdu(entries.append)
            try:
                result = (session.send_apdu_unrestricted(command, confirmed=True) if unrestricted
                          else session.send_apdu(command))
            finally:
                unsubscribe()
            return result, entries[-1] if entries else None
        self.ctx.run(send, done, lambda _: self.ctx.notify('APDU failed. Check the masked log and card state. No retry was sent.', 'error'), 'Sending APDU once…')

    def _set_unrestricted(self, enabled):
        self.unrestricted = bool(enabled)
        self.ctx.emit('unrestricted-apdu', self.unrestricted)
        self.mode_banner.setProperty('tone', 'danger' if enabled else 'info')
        self.mode_banner.style().unpolish(self.mode_banner)
        self.mode_banner.style().polish(self.mode_banner)
        self.mode_title.setObjectName('danger' if enabled else 'section')
        self.mode_title.style().unpolish(self.mode_title)
        self.mode_title.style().polish(self.mode_title)
        self.mode_title.setText('Unrestricted mode · unlocked' if enabled else 'Read-only mode · locked')
        self.mode_hint.setText('Any APDU can modify or block this card. Commands are sent once and audited; recovery snapshots exclude keys. Lock this mode when finished.' if enabled else 'The console accepts read-only commands. Unlocking unrestricted mode requires an explicit session confirmation.')
        self.send_button.setText('Send unrestricted APDU once' if enabled else 'Send read-only APDU')
        self.command.setAccessibleName('Unrestricted APDU' if enabled else 'Raw read-only APDU')
        self.console_heading.setText('Unrestricted APDU console' if enabled else 'Read-only APDU console')
        self.console_info.setText('Any APDU is allowed. Commands are sent once and audited.' if enabled else self.safe_console_text)
        self.unlock_button.setEnabled(not enabled)
        self.lock_button.setEnabled(bool(enabled))

    def _unlock(self):
        if not self.ctx.session():
            return
        session = self.ctx.session()
        text, accepted = QInputDialog.getText(self, 'Unlock unrestricted APDU mode',
            'Any APDU will be sent once, including VERIFY, UPDATE, CREATE and vendor commands.\n'
            'Wrong credentials can block the card. Recovery snapshots exclude keys.\nType I UNDERSTAND to unlock for this session:')
        if accepted and text == 'I UNDERSTAND' and self.ctx.session() is session:
            self._set_unrestricted(True)

    def _launch_shell(self):
        import subprocess
        import sys
        import tempfile
        from ..shell import locate_shell, terminal_command, mac_launcher_content
        session = self.ctx.session()
        if not session or session.__class__.__module__.endswith('.engine.fake'):
            return
        try:
            script = locate_shell(self.ctx.settings().get('pysim_shell_path'))
            index = session.info.reader.index
            launcher = None
            if sys.platform == 'darwin':
                with tempfile.NamedTemporaryFile('w', suffix='.command', prefix='netlabs-pysim-', delete=False) as stream:
                    stream.write(mac_launcher_content(script, index))
                    launcher = Path(stream.name)
                launcher.chmod(0o700)
            command = terminal_command(script, index, mac_launcher=launcher)
        except (OSError, ValueError) as exc:
            self.ctx.notify(str(exc), 'error')
            return
        self.shell_reader = (index, session.info.profile_id if session.info.profile_overridden else None)
        # drop_card queues close on the serial worker; the next job therefore
        # launches only after the reader handle has actually been released.
        self.ctx.drop_card()
        self.reconnect_button.setEnabled(True)
        self.ctx.run(lambda: subprocess.Popen(command), lambda _: self.ctx.notify('pySim-shell opened. Close it before clicking Reconnect.'),
                     lambda _: self.ctx.notify('Could not open the terminal. Click Reconnect to use the card here.', 'error'), 'Opening pySim-shell…')

    def _reconnect(self):
        if self.shell_reader:
            index, override = self.shell_reader
            self.ctx.connect_card(index, override)
            self.reconnect_button.setEnabled(False)

    def _copy_log(self):
        self._render_log()
        QApplication.clipboard().setText(self.log.toPlainText())

    def _export(self):
        self._render_log()
        filename, _ = QFileDialog.getSaveFileName(self, 'Export masked APDU log', 'apdu-log.txt', 'Text (*.txt)')
        if filename:
            try:
                Path(filename).write_text(self.log.toPlainText())
            except OSError as exc:
                self.ctx.notify(f'Cannot export log: {exc}', 'error')


def create_page(ctx: AppContext) -> QWidget:
    """Create expert inspection tools."""
    return ExpertPage(ctx)
