import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pixel(x: float, y: float) -> tuple[int, int, int, int]:
    size = 1.0
    corner = 0.22
    cx = min(max(x, corner), size - corner)
    cy = min(max(y, corner), size - corner)
    if (x - cx) ** 2 + (y - cy) ** 2 > corner**2:
        return (0, 0, 0, 0)

    shade = max(0.0, min(1.0, 1.0 - math.hypot(x - 0.5, y - 0.45) / 0.9))
    background = (int(13 + 19 * shade), int(7 + 7 * shade), int(24 + 32 * shade))
    radius = math.hypot(x - 0.5, y - 0.5)
    if 0.302 < radius < 0.342:
        return (85, 228, 215, 255)
    if 0.293 < x < 0.707 and 0.318 < y < 0.414:
        return (247, 243, 255, 255)
    if 0.453 < x < 0.547 and 0.398 < y < 0.682:
        return (247, 243, 255, 255)
    return (*background, 255)


def chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def write_png(path: Path, size: int) -> None:
    scale = 3
    extent = size * scale
    source = bytearray()
    for y in range(extent):
        ny = (y + 0.5) / extent
        for x in range(extent):
            nx = (x + 0.5) / extent
            source.extend(pixel(nx, ny))

    rgba = bytearray()
    for y in range(size):
        rgba.append(0)
        for x in range(size):
            start = (y * scale * extent + x * scale) * 4
            samples = [
                source[start + (dy * extent + dx) * 4 : start + (dy * extent + dx) * 4 + 4]
                for dy in range(scale)
                for dx in range(scale)
            ]
            rgba.extend(sum(sample[channel] for sample in samples) // len(samples) for channel in range(4))

    header = struct.pack(">2I5B", size, size, 8, 6, 0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rgba, 9)) + chunk(b"IEND", b""))


def main() -> None:
    for size in (192, 512):
        write_png(ROOT / f"frontend/www/assets/icons/icon-{size}.png", size)
    for density, size in (("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)):
        for name in ("ic_launcher", "ic_launcher_round"):
            write_png(ROOT / f"android/app/src/main/res/mipmap-{density}/{name}.png", size)


if __name__ == "__main__":
    main()
