"""Final typography and cross-page geometry checks; in-memory cards only."""
from pathlib import Path
import tomllib

import pytest
from fontTools.ttLib import TTFont
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont, QFontDatabase, QPalette, QRawFont
from PySide6.QtWidgets import QLabel, QPushButton, QFrame, QSizePolicy

from netlabs_sim_studio.engine.fake import FakeCardService
from netlabs_sim_studio.gui.app import MainWindow
from netlabs_sim_studio.gui.context import Context
from netlabs_sim_studio.gui.dialogs import AboutDialog
from netlabs_sim_studio.gui.theme import ASSETS, CHIPS, PALETTES, load_fonts, logo_pixmap, splash_pixmap, stylesheet
from netlabs_sim_studio.gui.widgets import Card, Chip, FormLayout


@pytest.mark.parametrize('weight,style', [(400, 'Regular'), (500, 'Medium'), (600, 'SemiBold'), (700, 'Bold')])
def test_static_faces_resolve_to_real_weight_outlines(qapp, weight, style):
    assert load_fonts()[0] == 'Instrument Sans'
    assert style in QFontDatabase.styles('Instrument Sans')
    path = ASSETS / 'fonts' / f'instrument-sans-latin-{weight}.ttf'
    with TTFont(path) as font:
        assert 'fvar' not in font
        assert font['OS/2'].usWeightClass == weight
        assert font['name'].getDebugName(16) == 'Instrument Sans'
        assert font['name'].getDebugName(17) == style
        assert 'Copyright' in font['name'].getDebugName(0)
    requested = QFont('Instrument Sans')
    requested.setWeight(QFont.Weight(weight))
    requested.setPixelSize(26)
    resolved = QRawFont.fromFont(requested)
    assert (resolved.familyName(), resolved.styleName(), resolved.weight()) == ('Instrument Sans', style, weight)
    # Check the actual selected face, rather than QFont's requested weight (a
    # variable Regular font can report a requested Bold without changing glyphs).
    assert int.from_bytes(bytes(resolved.fontTable('OS/2'))[4:6], 'big') == weight
    assert bytes(resolved.fontTable('glyf'))


def test_static_fonts_ship_in_wheels_and_bundles():
    root = Path(__file__).resolve().parents[2]
    data = tomllib.loads((root / 'pyproject.toml').read_text())['tool']['setuptools']['package-data']['netlabs_sim_studio.gui']
    spec = (root / 'packaging/netlabs-sim-studio.spec').read_text()
    assert 'assets/fonts/*.ttf' in data and 'assets/fonts/*.ttf' in spec
    assert 'SIL OPEN FONT LICENSE' in (ASSETS / 'fonts/Instrument-Sans-OFL.txt').read_text()


@pytest.mark.parametrize('mode', ['dark', 'light'])
def test_callout_headings_weights_and_keyboard_focus(qtbot, mode):
    card = Card('Normal section', 'Test state')
    qtbot.addWidget(card)
    card.setProperty('tone', 'brand')
    card.setStyleSheet(stylesheet(mode))
    key = QLabel('ICCID')
    key.setProperty('role', 'kv-key')
    card.body.addWidget(key)
    chip = Chip('Profile', 'brand')
    card.body.addWidget(chip)
    button = QPushButton('Queue changes')
    button.setProperty('variant', 'primary')
    card.body.addWidget(button)
    card.resize(500, 240)
    card.show()
    qtbot.wait(1)
    assert card.palette().color(QPalette.ColorRole.Window).name().upper() == CHIPS[mode]['info'][0]
    assert card.title.palette().color(QPalette.ColorRole.WindowText).name().upper() == PALETTES[mode]['text']
    for label, weight in ((card.title, 600), (key, 600), (card.body.itemAt(0).widget(), 700), (button, 600)):
        assert QRawFont.fromFont(label.font()).weight() == weight
    assert chip.width() < card.width() // 2
    for variant in ('primary', 'secondary', 'ghost', 'danger', 'chip'):
        button.setProperty('variant', variant if variant != 'chip' else 'secondary')
        button.setProperty('chip', 'neutral' if variant == 'chip' else None)
        button.style().unpolish(button)
        button.style().polish(button)
        button.clearFocus()
        qtbot.wait(1)
        before = button.grab().toImage()
        button.setFocus(Qt.FocusReason.TabFocusReason)
        qtbot.wait(1)
        assert button.hasFocus()
        assert button.grab().toImage() != before, variant


@pytest.mark.parametrize('mode', ['dark', 'light'])
@pytest.mark.parametrize('profile', ['sysmo-sja2', 'sysmo-sja5', 'eastcompeace', 'generic'])
def test_all_pages_share_grid_and_readable_controls(qtbot, mode, profile):
    ctx = Context(FakeCardService({0: profile}))
    ctx.settings()['theme'] = mode
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    try:
        window.show()
        ctx.start()
        ctx.connect_card(0)
        qtbot.waitUntil(lambda: ctx.snapshot() is not None and not ctx._jobs)
        header_positions = []
        for index, page in enumerate(window.pages):
            window.navigation.setCurrentRow(index)
            qtbot.wait(2)
            title = window.modules[index].TITLE
            header_positions.append((page.title.mapTo(page, QPoint()).y(), page.subtitle.mapTo(page, QPoint()).y()))
            assert page.scroll.horizontalScrollBar().maximum() == 0, title
            assert page.body.spacing() == 12
            for panel in page.findChildren(QFrame, 'panel'):
                margins = panel.layout().contentsMargins()
                assert (margins.left(), margins.top(), margins.right(), margins.bottom()) == (20, 20, 20, 20), title
                actions = []
                for action in panel.findChildren(QPushButton):
                    ancestor = action.parentWidget()
                    while ancestor and ancestor.objectName() != 'panel':
                        ancestor = ancestor.parentWidget()
                    if ancestor is panel and action.property('variant') == 'primary':
                        actions.append(action)
                assert len(actions) <= 1, (title, panel.findChildren(QLabel)[0].text())
            for button in page.findChildren(QPushButton):
                if button.isVisibleTo(page):
                    assert button.height() >= 36, (title, button.text(), button.height())
                    assert button.width() >= button.sizeHint().width(), (title, button.text(), button.width(), button.sizeHint().width())
            for label in page.findChildren(QLabel):
                if label.property('chip'):
                    assert label.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Maximum, (title, label.text())
                    if label.wordWrap() and label.isVisibleTo(page):
                        assert label.height() >= label.heightForWidth(label.width()), (title, label.text())
                if label.objectName() == 'section' and label.isVisibleTo(page):
                    colour = label.palette().color(QPalette.ColorRole.WindowText).name().upper()
                    assert colour == PALETTES[mode]['text'], (title, label.text(), colour)
            for form in page.findChildren(FormLayout):
                assert form.labelAlignment() == Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        assert len(set(header_positions)) == 1, header_positions
        profile_chip = window.pages[0].profile_chip
        assert profile_chip.palette().color(QPalette.ColorRole.Window).name().upper() == CHIPS[mode]['brand'][0]
        overview = window.pages[1]
        assert {value.font().pixelSize() for value in overview.stats.values()} == {18}
        assert overview.stats['IMSI'].font().family() == 'IBM Plex Mono'
        assert all(value.font().family() == 'Instrument Sans' for name, value in overview.stats.items() if name != 'IMSI')
        vault = next(p for m, p in zip(window.modules, window.pages, strict=False) if m.TITLE == 'Vault')
        assert vault.status.text() == 'Off'
        assert vault.status.font().pixelSize() == 22
        assert vault.countdown.font().family() == 'Instrument Sans'
        assert 'Only the switch is active' in vault.access_hint.text()
        assert not any(vault.buttons[name].isEnabled() for name in ('unlockVault', 'lockVault', 'changePassphrase'))
    finally:
        window.close()


@pytest.mark.parametrize('mode', ['dark', 'light'])
def test_about_and_splash_use_the_correct_complete_logo(qtbot, mode):
    about = AboutDialog(mode)
    qtbot.addWidget(about)
    about.show()
    logo = next(x for x in about.findChildren(QLabel) if x.accessibleName() == 'netLabs!UG')
    assert not logo.pixmap().isNull()
    assert abs(logo.pixmap().height() - logo.pixmap().width() * 88 / 306) <= 1
    assert about.palette().color(QPalette.ColorRole.Window).name().upper() == PALETTES[mode]['bg']
    splash = splash_pixmap(mode).toImage()
    source = logo_pixmap(mode, 306).toImage()
    assert splash.pixelColor(0, 0).name().upper() == PALETTES[mode]['surface']
    # The entire full-colour logo is inside the plate with a 32 logical px inset.
    assert splash.width() >= source.width() + 128
    assert splash.height() >= source.height() + 128
    for x, y in ((20, 80), (170, 80), (310, 80), (500, 80)):
        if source.pixelColor(x, y).alpha() == 255:
            assert splash.pixelColor(x + 64, y + 64) == source.pixelColor(x, y)
