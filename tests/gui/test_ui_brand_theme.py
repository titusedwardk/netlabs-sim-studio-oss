"""Brand contrast, assets and public shared-widget contract (synthetic UI only)."""
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from PIL import Image
from PySide6.QtGui import QFontDatabase, QPalette
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton

from netlabs_sim_studio.gui.theme import ASSETS, CHIPS, PALETTES, app_icon, load_fonts, palette, stylesheet
from netlabs_sim_studio.gui.widgets import Card, Chip, StatTile, KeyValueGrid, Callout, EmptyState, Page
from netlabs_sim_studio.gui.context import Context
from netlabs_sim_studio.gui.app import MainWindow
from netlabs_sim_studio.gui.dialogs import AboutDialog, AdmDialog, ReviewDialog
from netlabs_sim_studio.gui.screenshot import contact_sheet, render
from doubles import FakeService


def contrast(a, b):
    def luminance(colour):
        channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return sum(c * k for c, k in zip(linear, (0.2126, 0.7152, 0.0722), strict=False))
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_wcag_aa_body_actions_chips_and_disabled(mode):
    p = PALETTES[mode]
    for foreground in ('text', 'muted', 'disabled'):
        for background in ('bg', 'surface', 'raised'):
            assert contrast(p[foreground], p[background]) >= 4.5, (mode, foreground, background)
    for background in ('accent', 'hover'):
        assert contrast(p['ink'], p[background]) >= 4.5
    for kind, (background, foreground) in CHIPS[mode].items():
        assert contrast(foreground, background) >= 4.5, (mode, kind)
    assert contrast('#14171A', p['signal']) >= 4.5
    assert contrast(p['text'], p['selection']) >= 4.5


@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_native_palette_matches_theme(qapp, mode):
    p = palette(mode)
    assert p.color(QPalette.ColorRole.Base).name().upper() == PALETTES[mode]['surface']
    assert contrast(p.color(QPalette.ColorRole.HighlightedText).name(), p.color(QPalette.ColorRole.Highlight).name()) >= 4.5
    assert contrast(p.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text).name(), p.color(QPalette.ColorRole.AlternateBase).name()) >= 4.5


def test_bundled_font_registration_is_idempotent(qapp):
    assert load_fonts() == ('Instrument Sans', 'IBM Plex Mono')
    assert load_fonts() == ('Instrument Sans', 'IBM Plex Mono')
    assert qapp.font().family() == 'Instrument Sans'
    for name in ('Instrument-Sans-OFL.txt', 'IBM-Plex-Mono-OFL.txt'):
        assert 'SIL OPEN FONT LICENSE' in (ASSETS / 'fonts' / name).read_text()


def test_font_loading_falls_back_without_failure(qapp, monkeypatch):
    cached, font = qapp.property('netlabsFontFamilies'), qapp.font()
    try:
        qapp.setProperty('netlabsFontFamilies', None)
        monkeypatch.setattr(QFontDatabase, 'addApplicationFont', lambda _: -1)
        ui, mono = load_fonts()
        assert ui == QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()
        assert mono == QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    finally:
        qapp.setProperty('netlabsFontFamilies', cached)
        qapp.setFont(font)


def test_dark_logo_preserves_chromatic_pixels_and_alpha():
    source = Image.open(ASSETS / 'brand/netlabs-logo@2x.png').convert('RGBA')
    dark = Image.open(ASSETS / 'brand/netlabs-logo-dark@2x.png').convert('RGBA')
    assert source.size == dark.size == (306, 88)
    lifted = 0
    for original, changed in zip(source.get_flattened_data(), dark.get_flattened_data(), strict=False):
        assert original[3] == changed[3]
        if max(original[:3]) - min(original[:3]) > 8:
            assert original == changed
        if original != changed:
            lifted += 1
            assert min(changed[:3]) >= 207
    assert lifted > 500


def test_icon_renders_all_desktop_sizes(qapp):
    root = Path(__file__).resolve().parents[2]
    source = ASSETS / 'brand/netlabs-sim-studio.svg'
    ET.parse(source)
    assert (root / 'packaging/linux/netlabs-sim-studio.svg').read_bytes() == source.read_bytes()
    assert not app_icon().pixmap(64, 64).isNull()
    for size in (16, 32, 48, 64, 128, 256, 512):
        assert Image.open(ASSETS / f'brand/icon-{size}.png').size == (size, size)
    for size in (16, 32, 128, 256, 512):
        for scale, suffix in ((1, ''), (2, '@2x')):
            assert Image.open(root / f'packaging/macos/netlabs-sim-studio.iconset/icon_{size}x{size}{suffix}.png').size == (size * scale, size * scale)


@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_entire_public_style_vocabulary(qapp, mode):
    qss = stylesheet(mode)
    for prop, values in {'variant': ('primary', 'secondary', 'ghost', 'danger'),
                         'role': ('eyebrow', 'stat-value', 'stat-label', 'mono', 'kv-key', 'kv-value', 'help'),
                         'chip': ('ok', 'neutral', 'info', 'warn', 'danger', 'brand'),
                         'tone': ('info', 'warn', 'danger', 'brand')}.items():
        for value in values:
            assert f'[{prop}="{value}"]' in qss
    for name in ('title', 'subtitle', 'section', 'muted', 'panel', 'chip', 'rejectBadge',
                 'updatedBadge', 'notUpdatedBadge', 'pass', 'fail', 'available', 'warning', 'danger', 'brand', 'vaultStatus'):
        assert '#' + name in qss
    assert '[hex="true"]' in qss and '[primary="true"]' in qss


def test_shared_helpers_preserve_page_contract(qtbot):
    ctx = Context(FakeService())
    try:
        page = Page(ctx, 'Title', 'Subtitle', card_required=False)
        qtbot.addWidget(page)
        panel = page.panel('Section')
        assert panel.parentWidget().objectName() == 'panel'
        assert panel.contentsMargins().left() == 20
        assert page.scroll.widget().layout() is page.body
        assert page.title.text() == 'Title' and page.subtitle.text() == 'Subtitle'
        helpers = [Card('Details', 'Card state'), Chip('Verified', 'ok'), StatTile('12', 'Files'),
                   KeyValueGrid({'Profile': 'Generic'}), Callout('Read first', 'warn'),
                   EmptyState('card', 'Connect a card', 'Select a reader.', QPushButton('Connect'))]
        for helper in helpers:
            panel.addWidget(helper)
        assert helpers[1].property('chip') == 'ok'
        assert helpers[2].value.property('role') == 'stat-value'
        assert helpers[4].property('tone') == 'warn'
        assert helpers[3].add_row('ICCID', '001').property('role') == 'kv-value'
    finally:
        ctx.shutdown()


@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_shell_branding_badge_and_dialogs(qtbot, mode):
    ctx = Context(FakeService())
    ctx.settings()['theme'] = mode
    try:
        window = MainWindow(ctx)
        qtbot.addWidget(window)
        window.show()
        qtbot.waitUntil(lambda: window.pending_badge.width() > 0)
        assert window.windowTitle() == 'netLabs!UG SIM Studio'
        assert not window.windowIcon().isNull() and not window.brand_logo.pixmap().isNull()
        assert window.card_labels['ICCID'].property('role') == 'mono'
        assert window.card_labels['IMSI'].property('role') == 'mono'
        ctx.pending_changed.emit(123)
        qtbot.wait(1)
        assert window.pending_badge.text() == '123'
        assert window.pending.rect().contains(window.pending_badge.geometry())
        assert window.pending.property('variant') == 'primary'
        assert window.navigation.count() == 15
        assert window.navigation.verticalScrollBar().maximum() == 0
        about = AboutDialog(mode, window)
        qtbot.addWidget(about)
        assert any('Version ' in x.text() for x in about.findChildren(QLabel))
        adm = AdmDialog(ctx, window)
        qtbot.addWidget(adm)
        assert adm.input.echoMode() == QLineEdit.EchoMode.Password
        assert not adm.verify.isEnabled()
        review = ReviewDialog(ctx, window)
        qtbot.addWidget(review)
        assert not review.apply.isEnabled()
    finally:
        ctx.shutdown()


def test_contact_sheet_and_profile_validation(qapp, tmp_path):
    shot = ASSETS / 'brand/icon-128.png'
    output = contact_sheet([(shot, 'Generic · Card')], tmp_path, 'light')
    assert Image.open(output).size == (1800, 254)
    with pytest.raises(ValueError, match='Choose fake profiles'):
        render(tmp_path, real_fake=True, profiles=['hardware'])
    with pytest.raises(ValueError, match='requires --real-fake'):
        render(tmp_path, profiles=['generic'])


def test_screenshot_cli_new_and_legacy_output_forms(monkeypatch, tmp_path):
    from netlabs_sim_studio.gui import screenshot
    calls = []
    def fake_render(destination, mode, **kwargs):
        calls.append((destination, mode, kwargs))
        return []
    monkeypatch.setattr(screenshot, 'render', fake_render)
    assert screenshot.main(['--real-fake', '--theme', 'light', '--profiles', 'generic,sysmo-sja5', '--out', str(tmp_path), '--contact-sheet']) == 0
    assert calls[-1] == (tmp_path, 'light', dict(real_fake=True, qa_states=False, profiles=['generic', 'sysmo-sja5'], make_contact_sheet=True))
    assert screenshot.main([str(tmp_path)]) == 0
    assert calls[-1][0] == tmp_path
    with pytest.raises(SystemExit):
        screenshot.main(['--profiles', 'generic', '--out', str(tmp_path)])
