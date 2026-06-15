#!/usr/bin/env python3
"""Generate the RentScout 480x480 logo as a PNG using only the stdlib.

A white map-pin with a house knocked out of it, on a rounded pink badge
(a nod to the Xiaohongshu / Little Red Book source the listings come from).

Rendered at SSAA x3 and box-downsampled for anti-aliased edges. No third-party
deps so it runs anywhere Python does.

    python3 assets/make_logo.py            # writes assets/logo.png
    python3 assets/make_logo.py out.png 512
"""
import math
import struct
import sys
import zlib
from pathlib import Path

SIZE = int(sys.argv[2]) if len(sys.argv) > 2 else 480
SS = 3  # supersampling factor


def _lerp(a, b, t):
    return a + (b - a) * t


# ---- geometry, all in output (post-downsample) coordinate space ----
CX = SIZE / 2
RECT_R = SIZE * 0.235                       # badge corner radius
GRAD_TOP = (255, 46, 77)                    # #FF2E4D
GRAD_BOT = (255, 92, 118)                   # #FF5C76

DISK_CY = SIZE * 0.408
DISK_R = SIZE * 0.250
TIP_Y = SIZE * 0.820
TRI = (                                     # teardrop tail
    (CX - DISK_R * 0.72, DISK_CY + DISK_R * 0.70),
    (CX + DISK_R * 0.72, DISK_CY + DISK_R * 0.70),
    (CX, TIP_Y),
)

HOUSE_CY = DISK_CY - SIZE * 0.012
BODY_HW = SIZE * 0.097                       # half-width of house body
BODY_TOP = HOUSE_CY - SIZE * 0.004
BODY_BOT = HOUSE_CY + SIZE * 0.118
ROOF = (
    (CX, HOUSE_CY - SIZE * 0.140),           # apex
    (CX - SIZE * 0.135, BODY_TOP),           # left eave
    (CX + SIZE * 0.135, BODY_TOP),           # right eave
)


def _in_triangle(px, py, tri):
    (ax, ay), (bx, by), (cx, cy) = tri

    def sign(x1, y1, x2, y2, x3, y3):
        return (x1 - x3) * (y2 - y3) - (x2 - x3) * (y1 - y3)

    d1 = sign(px, py, ax, ay, bx, by)
    d2 = sign(px, py, bx, by, cx, cy)
    d3 = sign(px, py, cx, cy, ax, ay)
    has_neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
    has_pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
    return not (has_neg and has_pos)


def _in_rounded_rect(px, py):
    # clamp toward the rounded-corner centres
    qx = min(max(px, RECT_R), SIZE - RECT_R)
    qy = min(max(py, RECT_R), SIZE - RECT_R)
    if px >= RECT_R and px <= SIZE - RECT_R:
        return 0 <= py <= SIZE
    if py >= RECT_R and py <= SIZE - RECT_R:
        return 0 <= px <= SIZE
    return math.hypot(px - qx, py - qy) <= RECT_R


def _bg(py):
    t = max(0.0, min(1.0, py / SIZE))
    return tuple(int(round(_lerp(GRAD_TOP[i], GRAD_BOT[i], t))) for i in range(3))


def _sample(px, py):
    """Return (r,g,b,a) for a single sub-pixel point."""
    if not _in_rounded_rect(px, py):
        return (0, 0, 0, 0)
    bg = _bg(py)
    in_pin = math.hypot(px - CX, py - DISK_CY) <= DISK_R or _in_triangle(px, py, TRI)
    if in_pin:
        in_house = (
            (BODY_TOP <= py <= BODY_BOT and abs(px - CX) <= BODY_HW)
            or _in_triangle(px, py, ROOF)
        )
        return (*bg, 255) if in_house else (255, 255, 255, 255)
    return (*bg, 255)


def render():
    out = bytearray()
    inv = 1.0 / (SS * SS)
    for oy in range(SIZE):
        out.append(0)  # PNG filter type 0 for this scanline
        for ox in range(SIZE):
            r = g = b = a = 0
            for sy in range(SS):
                py = oy + (sy + 0.5) / SS
                for sx in range(SS):
                    px = ox + (sx + 0.5) / SS
                    pr, pg, pb, pa = _sample(px, py)
                    r += pr; g += pg; b += pb; a += pa
            out += bytes((
                int(r * inv + 0.5), int(g * inv + 0.5),
                int(b * inv + 0.5), int(a * inv + 0.5),
            ))
    return bytes(out)


def _chunk(tag, data):
    c = tag + data
    return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)


def write_png(path, raw):
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)  # 8-bit RGBA
    idat = zlib.compress(raw, 9)
    Path(path).write_bytes(sig + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b""))


if __name__ == "__main__":
    dest = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).with_name("logo.png"))
    write_png(dest, render())
    kb = Path(dest).stat().st_size / 1024
    print(f"wrote {dest}  ({SIZE}x{SIZE}, {kb:.0f} KB)")
