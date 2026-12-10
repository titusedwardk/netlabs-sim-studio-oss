"""Rebuild the dark wordmark and platform icons locally. No network or hardware.

Run with the project venv from any directory. Pillow preserves every chromatic
pixel of the official raster, lifting only neutral grey pixels. Qt renders SVG.
"""
from pathlib import Path
import os
from PIL import Image
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
def main():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    _app = QApplication.instance() or QApplication(['brand-assets'])
    source = Image.open(HERE / 'netlabs-logo@2x.png').convert('RGBA')
    dark = source.copy()
    for y in range(source.height):
        for x in range(source.width):
            r, g, b, a = source.getpixel((x, y))
            # Neutral anti-aliased edges have equal channels too. Preserve alpha and
            # all blue/orange pixels exactly; map greys monotonically into light grey.
            if a and max(r, g, b) - min(r, g, b) <= 8:
                grey = round(207 + (r + g + b) / 3 * 28 / 255)
                dark.putpixel((x, y), (grey, grey, grey, a))
    dark.save(HERE / 'netlabs-logo-dark@2x.png')
    renderer = QSvgRenderer(str(HERE / 'netlabs-sim-studio.svg'))
    renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
    for size in (16, 32, 48, 64, 128, 256, 512, 1024):
        image = QImage(QSize(size, size), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        image.save(str(HERE / f'icon-{size}.png'))
    linux = ROOT / 'packaging/linux'
    linux.joinpath('netlabs-sim-studio.svg').write_text((HERE / 'netlabs-sim-studio.svg').read_text())
    iconset = ROOT / 'packaging/macos/netlabs-sim-studio.iconset'
    iconset.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 128, 256, 512):
        for scale, suffix in ((1, ''), (2, '@2x')):
            (iconset / f'icon_{size}x{size}{suffix}.png').write_bytes((HERE / f'icon-{size * scale}.png').read_bytes())
    # Review image at a common scale against the official raster crop.
    comparison = Image.new('RGB', (768, 440), '#FFFFFF')
    for x, im in ((0, source.crop((0, 0, 96, 88))), (384, Image.open(HERE / 'icon-512.png'))):
        im.thumbnail((352, 352), Image.Resampling.LANCZOS)
        if im.width < 300:
            im = im.resize((352, 323), Image.Resampling.NEAREST)
        comparison.paste(im, (x + 16, 24), im)
    comparison.save('/tmp/netlabs-icon-comparison.png')


if __name__ == '__main__':
    main()
