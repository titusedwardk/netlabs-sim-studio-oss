"""Wrap the existing PNG sizes in a Windows Vista+ ICO, without new libraries."""
from pathlib import Path
import struct
import sys


def make_icon(destination: Path) -> None:
    brand = Path(__file__).resolve().parents[2] / 'src/netlabs_sim_studio/gui/assets/brand'
    images = []
    for size in (16, 32, 48, 64, 128, 256):
        data = (brand / f'icon-{size}.png').read_bytes()
        if data[:8] != b'\x89PNG\r\n\x1a\n' or struct.unpack('>II', data[16:24]) != (size, size):
            raise ValueError(f'Invalid {size}px PNG icon')
        images.append((size, data))
    offset = 6 + 16 * len(images)
    entries = []
    for size, data in images:
        entries.append(struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(struct.pack('<HHH', 0, 1, len(images)) + b''.join(entries)
                            + b''.join(data for _, data in images))


if __name__ == '__main__':
    make_icon(Path(sys.argv[1]))
