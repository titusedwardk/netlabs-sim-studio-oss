"""Build Qt-compatible static Instrument Sans faces from the bundled OFL source.

Run with the development venv: python path/to/generate_fonts.py. No downloads.
The original WOFF2 and Instrument-Sans-OFL.txt remain alongside these instances.
"""
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont


ROOT = Path(__file__).resolve().parent
WEIGHTS = {400: 'Regular', 500: 'Medium', 600: 'SemiBold', 700: 'Bold'}


def generate() -> None:
    for weight, style in WEIGHTS.items():
        with TTFont(ROOT / 'instrument-sans-latin-variable.woff2', recalcTimestamp=False) as source:
            axes = {axis.axisTag: axis.defaultValue for axis in source['fvar'].axes}
            axes['wght'] = weight
            font = instantiateVariableFont(source, axes, inplace=False)
            font.flavor = None  # Save uncompressed sfnt/TTF, not WOFF2.
            # All four faces share a typographic family. Legacy name pairs also
            # group Regular/Bold correctly on platforms with four-face families.
            family = 'Instrument Sans'
            legacy_family = family if weight in (400, 700) else f'{family} {style}'
            legacy_style = 'Bold' if weight == 700 else 'Regular'
            names = {1: legacy_family, 2: legacy_style, 3: f'{family}-{style}-static',
                     4: f'{family} {style}', 6: f'InstrumentSans-{style}', 16: family, 17: style}
            for name_id, value in names.items():
                for platform, encoding, language in ((3, 1, 0x409), (1, 0, 0)):
                    font['name'].setName(value, name_id, platform, encoding, language)
            font['OS/2'].usWeightClass = weight
            font['OS/2'].fsSelection &= ~((1 << 5) | (1 << 6))
            font['OS/2'].fsSelection |= 1 << (5 if weight == 700 else 6)
            font['head'].macStyle &= ~1
            if weight == 700:
                font['head'].macStyle |= 1
            output = ROOT / f'instrument-sans-latin-{weight}.ttf'
            font.save(output)
            print(output.name)


if __name__ == '__main__':
    generate()
