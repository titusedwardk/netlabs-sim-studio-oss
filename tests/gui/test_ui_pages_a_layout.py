"""Presentation regressions against isolated, in-memory cards only."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit, QScrollArea, QPushButton

from netlabs_sim_studio.api import AdmStatus
from netlabs_sim_studio import codecs
from netlabs_sim_studio.engine.fake import FakeCardService
from netlabs_sim_studio.engine.fake import TEST_K, TEST_OPC
from netlabs_sim_studio.gui.app import MainWindow
from netlabs_sim_studio.gui.context import Context


@pytest.fixture
def studio(qtbot):
    windows = []

    def create(profile='sysmo-sja2', theme='dark'):
        ctx = Context(FakeCardService({0: profile}))
        ctx.settings()['theme'] = theme
        window = MainWindow(ctx)
        windows.append(window)
        qtbot.addWidget(window)
        window.resize(1440, 900)
        window.show()
        ctx.start()
        ctx.connect_card(0)
        qtbot.waitUntil(lambda: ctx.snapshot() is not None and not ctx._jobs)
        return ctx, window, {module.TITLE: page for module, page in zip(window.modules, window.pages, strict=False)}

    yield create
    for window in windows:
        window.close()


@pytest.mark.parametrize('profile', ['sysmo-sja2', 'sysmo-sja5', 'eastcompeace'])
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_pages_fit_and_preserve_masking(studio, qtbot, profile, theme):
    ctx, window, pages = studio(profile, theme)
    for title in ('Card', 'Overview', 'Identity', 'Network', 'Authentication', 'AKA test', 'Services'):
        page = pages[title]
        window.navigation.setCurrentRow(window.pages.index(page))
        qtbot.wait(5)
        scroll = page.findChild(QScrollArea)
        assert scroll.horizontalScrollBar().maximum() == 0, title
    for edit in (pages['Authentication'].k, pages['Authentication'].operator, pages['AKA test'].k, pages['AKA test'].opc):
        assert edit.echoMode() == QLineEdit.EchoMode.Password
        assert edit.property('hex') is True
    overview = pages['Overview']
    assert overview.stats['IMSI'].text() == codecs.decode_imsi(ctx.snapshot().get('MF/ADF.USIM/EF.IMSI').raw)
    assert overview.stats['PLMN'].text() == '001 / 01'
    assert overview.stats['SPN'].text() == 'netLabs!UG-5G'
    assert overview.stats['Services enabled'].text() == ('17' if profile == 'sysmo-sja5' else '14')
    assert overview.details_contents.isHidden()
    assert overview.export.property('variant') == 'ghost'
    assert overview.location_chips['LOCI'].property('chip') == ('danger' if profile == 'eastcompeace' else 'neutral')
    assert pages['Card'].profile_chip.property('chip') == 'brand'
    assert len(pages['Card'].capability_chips) == len(ctx.capability_states)
    assert all(chip.property('chip') in ('ok', 'neutral', 'danger') for chip in pages['Card'].capability_chips.values())
    assert pages['Card'].probe.isEnabled() == (profile == 'eastcompeace')
    assert not pages['Authentication'].advanced.isChecked()
    assert pages['Services'].list.count() == (96 if profile == 'eastcompeace' else 136)


def test_overview_reflows_and_clears_card_state(studio, qtbot):
    ctx, window, pages = studio()
    overview = pages['Overview']
    window.navigation.setCurrentRow(window.pages.index(overview))
    qtbot.waitUntil(lambda: overview.sections.columns == 3)
    window.resize(1180, 900)
    qtbot.waitUntil(lambda: overview.sections.columns == 2)
    assert overview.findChild(QScrollArea).horizontalScrollBar().maximum() == 0
    overview.details_toggle.setChecked(True)
    assert not overview.details_contents.isHidden()
    ctx.adm = AdmStatus(True, None)
    ctx.emit('adm', ctx.adm)
    assert overview.stats['ADM state'].text() == 'Verified'
    assert overview.stats['ADM state'].property('chip') == 'ok'
    ctx.drop_card()
    assert all(value.text() == '—' for value in overview.stats.values())
    assert overview.details_contents.isHidden()
    assert overview.detail_layout.count() == 0
    assert not overview.location_chips


def test_network_headers_and_technology_cells_are_usable(studio, qtbot):
    _, window, pages = studio()
    network = pages['Network']
    window.navigation.setCurrentRow(window.pages.index(network))
    qtbot.wait(5)
    assert network.imsi.maximumWidth() == 560
    for col in range(network.table.columnCount()):
        title = network.table.horizontalHeaderItem(col).text()
        assert network.table.columnWidth(col) >= network.table.fontMetrics().horizontalAdvance(title) + 12
    check = network.table.cellWidget(0, 2)
    was_checked = check.isChecked()
    qtbot.mouseClick(check, Qt.MouseButton.LeftButton, pos=check.rect().center())
    assert check.isChecked() != was_checked
    assert network.table.item(0, 0).textAlignment() & Qt.AlignmentFlag.AlignHCenter


def test_auth_disclosure_and_help_do_not_change_typed_inputs(studio):
    ctx, _, pages = studio()
    auth = pages['Authentication']
    assert 'Subscriber authentication key' in auth.k.toolTip()
    auth.k.setText('11' * 16)
    auth.operator.setText('22' * 16)
    auth.advanced.setChecked(True)
    assert not auth.advanced_contents.isHidden()
    auth.advanced.setChecked(False)
    assert auth.advanced_contents.isHidden()
    assert auth.k.text() == '11' * 16 and auth.operator.text() == '22' * 16
    assert auth.queue_button.text() == 'Queue key change'
    primaries = [button for button in auth.findChildren(QPushButton) if button.property('variant') == 'primary']
    assert primaries == [auth.queue_button]
    ctx.drop_card()
    assert not auth.k.text() and not auth.operator.text()


def test_service_count_tracks_all_items_while_searching(studio):
    _, _, pages = studio('eastcompeace')
    service = pages['Services']
    assert service.enabled_count.text() == '14'
    first = service.list.item(0)
    first.setCheckState(Qt.CheckState.Checked)
    assert service.enabled_count.text() == '15'
    service.search.setText('096')
    assert service.list.item(0).isHidden()
    assert not service.list.item(95).isHidden()
    assert service.enabled_count.text() == '15'
    assert service.warning.property('tone') == 'warn'
    assert service.list.itemDelegate().number_style.property('role') == 'mono'


def test_aka_result_styles_and_recovered_state_reset(studio, qtbot):
    ctx, _, pages = studio()
    aka = pages['AKA test']
    aka.k.setText(TEST_K)
    aka.opc.setText(TEST_OPC)
    aka.sqn.setText('10')
    aka._test()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert aka.result.text() == 'PASS' and aka.result.property('chip') == 'ok'
    aka.sqn.setText('1')
    aka._test()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert aka.result.text() == 'FAIL' and aka.result.property('chip') == 'danger'
    assert aka.recovered_sqn.text() == '10' and not aka.recovered_sqn.isHidden()
    assert aka.history.rowCount() == 2
    history = ' '.join(aka.history.item(row, col).text() for row in range(2) for col in range(4))
    assert TEST_K not in history and TEST_OPC not in history
    ctx.drop_card()
    assert aka.result.text() == 'Ready to test'
    assert aka.result.property('chip') == ''
    assert aka.recovered_sqn.isHidden() and not aka.recovered_sqn.text()
    assert aka.history.rowCount() == 0


def test_vendor_probe_presents_public_metadata_only(studio, qtbot, monkeypatch):
    from types import SimpleNamespace
    from netlabs_sim_studio.engine.profiles.eastcompeace import EastcompeaceProfile
    ctx, _, pages = studio('eastcompeace')
    card = pages['Card']
    candidate = 'MF/DF.TEST/EF.PUBLIC_METADATA'
    monkeypatch.setattr(EastcompeaceProfile, 'probe_read_only', lambda self, session: [candidate])
    monkeypatch.setattr(ctx.session(), 'file_info', lambda path: SimpleNamespace(structure='transparent', access={'update': 'ADM1'}))
    card._probe()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert card.probe_table.rowCount() == 1 and not card.probe_table.isHidden()
    assert card.probe_table.item(0, 0).text() == candidate
    assert card.probe_table.item(0, 1).text() == 'transparent'
    assert card.probe_table.item(0, 2).text() == 'update: ADM1'
    assert 'No secret data was read' in card.probe_result.text()
