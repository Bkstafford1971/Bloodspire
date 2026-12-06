"""Draws the Warrior Optimizer emblem (crossed swords behind a shield) and writes it to assets/.

Run:  python make_logo.py
Writes assets/logo_<size>.png for several sizes and assets/ChallengeFinder.ico.  Pure Python, no packages: it has
its own small anti-aliased polygon rasterizer.  Edit the shapes in `emblem()` and run again to change the logo.
"""
import math
import os
import struct
import zlib

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
SIZES = (16, 24, 32, 48, 56, 64, 128, 256)

# palette
OUTLINE = (14, 10, 8)
STEEL = (222, 216, 200)
STEEL_SHADE = (160, 154, 142)
BRASS = (207, 162, 58)
BRASS_DK = (143, 111, 34)
LEATHER = (92, 59, 34)
BLOOD = (168, 38, 30)
BLOOD_DK = (112, 24, 20)
BONE = (230, 220, 200)


# ------------------------------------------------------------------ geometry (unit square 0..256, y down)
def sword(tip, pommel, grow=0.0, shade=True):
    """Polygons for one sword as [(points, colour)], blade first.  `grow` fattens it (used for the dark outline)."""
    tx, ty = tip
    px, py = pommel
    dx, dy = px - tx, py - ty
    ln = math.hypot(dx, dy)
    ux, uy = dx / ln, dy / ln
    nx, ny = -uy, ux

    def at(t, w):
        return (tx + ux * ln * t + nx * w, ty + uy * ln * t + ny * w)

    g = grow
    out = []
    # blade (tip -> guard), light left half and shaded right half so it reads as bevelled steel
    left = [at(-g / ln, 0), at(0.10, -7 - g), at(0.60, -11 - g), at(0.60, 0), at(0.10, 0)]
    right = [at(-g / ln, 0), at(0.10, 7 + g), at(0.60, 11 + g), at(0.60, 0), at(0.10, 0)]
    if g:
        out.append(([at(-g / ln, 0), at(0.10, -7 - g), at(0.60, -11 - g), at(0.60, 11 + g), at(0.10, 7 + g)],
                    OUTLINE))
    else:
        out.append((left, STEEL))
        out.append((right, STEEL_SHADE if shade else STEEL))
    # crossguard
    cg = [at(0.595, -31 - g), at(0.595, 31 + g), at(0.66, 31 + g), at(0.66, -31 - g)]
    out.append((cg, OUTLINE if g else BRASS))
    # grip
    gr = [at(0.66, -6 - g), at(0.66, 6 + g), at(0.90, 6 + g), at(0.90, -6 - g)]
    out.append((gr, OUTLINE if g else LEATHER))
    # pommel
    cx, cy = at(0.95, 0)
    r = 11 + g
    out.append(([(cx + r * math.cos(a * math.pi / 12), cy + r * math.sin(a * math.pi / 12)) for a in range(24)],
                OUTLINE if g else BRASS))
    return out


def bezier(p0, p1, p2, n=14):
    pts = []
    for i in range(n + 1):
        t = i / n
        pts.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                    (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))
    return pts


def shield(scale=1.0, cx=128.0, cy=150.0):  # (scaled by the callers)
    pts = [(62, 82), (194, 82), (194, 138)]
    pts += bezier((194, 138), (194, 192), (128, 232))[1:]
    pts += bezier((128, 232), (62, 192), (62, 138))[1:]
    return [(cx + (x - cx) * scale, cy + (y - cy) * scale) for x, y in pts]


def emblem():
    """Back to front: swords (outline, then metal), shield outline, rim, field, spire."""
    tipL, tipR = (44, 8), (212, 8)
    pomL, pomR = (212, 248), (44, 248)           # swords cross: each runs from a top corner to the opposite bottom
    shapes = []
    for tip, pom in ((tipL, pomL), (tipR, pomR)):
        shapes += sword(tip, pom, grow=4)
    for tip, pom in ((tipL, pomL), (tipR, pomR)):
        shapes += sword(tip, pom)
    shapes.append((shield(1.07), OUTLINE))
    shapes.append((shield(1.0), BRASS))
    shapes.append((shield(0.86), BLOOD))
    # darker lower-right half of the field gives the shield some form
    inner = shield(0.86)
    cut = [(128, 82), (200, 82), (200, 240), (128, 240)]
    shapes.append((_clip_half(inner, 128), BLOOD_DK))
    # a bone spire, the namesake, rising from the field
    shapes.append(([(128, 100), (143, 188), (113, 188)], BONE))
    shapes.append(([(128, 100), (143, 188), (128, 188)], (190, 180, 160)))
    shapes.append(([(104, 188), (152, 188), (152, 196), (104, 196)], BRASS))
    return shapes


def _clip_half(poly, x0):
    """Keep the part of `poly` with x >= x0 (Sutherland-Hodgman against one vertical edge)."""
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ain, bin_ = a[0] >= x0, b[0] >= x0
        if ain:
            out.append(a)
        if ain != bin_:
            t = (x0 - a[0]) / (b[0] - a[0])
            out.append((x0, a[1] + t * (b[1] - a[1])))
    return out


# ------------------------------------------------------------------ rasterizer
def render(size, ss=4):
    """RGBA bytes for the emblem at size x size, anti-aliased by supersampling rows (exact horizontal coverage)."""
    k = size / 256.0
    img = [[(0.0, 0.0, 0.0, 0.0)] * size for _ in range(size)]    # premultiplied-free RGBA floats
    rows = [[[0.0, 0.0, 0.0, 0.0] for _ in range(size)] for _ in range(size)]
    for poly, col in emblem():
        pts = [(x * k, y * k) for x, y in poly]
        cov = [[0.0] * size for _ in range(size)]
        ymin = max(0, int(math.floor(min(p[1] for p in pts))))
        ymax = min(size - 1, int(math.ceil(max(p[1] for p in pts))))
        n = len(pts)
        for py in range(ymin, ymax + 1):
            for s in range(ss):
                y = py + (s + 0.5) / ss
                xs = []
                for i in range(n):
                    (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
                    if (y1 <= y < y2) or (y2 <= y < y1):
                        xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
                xs.sort()
                for j in range(0, len(xs) - 1, 2):
                    a, b = max(0.0, xs[j]), min(float(size), xs[j + 1])
                    if b <= a:
                        continue
                    ia, ib = int(a), min(size - 1, int(b))
                    row = cov[py]
                    if ia == ib:
                        row[ia] += (b - a) / ss
                    else:
                        row[ia] += (ia + 1 - a) / ss
                        for x in range(ia + 1, ib):
                            row[x] += 1.0 / ss
                        if ib < size:
                            row[ib] += (b - ib) / ss
        for py in range(ymin, ymax + 1):
            for px in range(size):
                c = min(1.0, cov[py][px])
                if c <= 0:
                    continue
                r, g, b, a = rows[py][px]
                na = c + a * (1 - c)                      # source-over
                if na > 0:
                    rows[py][px] = [(col[0] * c + r * a * (1 - c)) / na, (col[1] * c + g * a * (1 - c)) / na,
                                    (col[2] * c + b * a * (1 - c)) / na, na]
    out = bytearray()
    for py in range(size):
        out.append(0)                                     # PNG filter: none
        for px in range(size):
            r, g, b, a = rows[py][px]
            out += bytes((int(r + .5), int(g + .5), int(b + .5), int(a * 255 + .5)))
    return bytes(out)


def png_bytes(size):
    raw = render(size)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico_bytes(pngs):
    """A .ico that embeds PNG images (supported since Windows Vista)."""
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in pngs:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return head + entries + blobs


def main():
    os.makedirs(OUT, exist_ok=True)
    pngs = {}
    for s in SIZES:
        pngs[s] = png_bytes(s)
        with open(os.path.join(OUT, f"logo_{s}.png"), "wb") as f:
            f.write(pngs[s])
    with open(os.path.join(OUT, "ChallengeFinder.ico"), "wb") as f:
        f.write(ico_bytes([(s, pngs[s]) for s in (16, 32, 48, 256)]))
    print("wrote", len(SIZES), "PNGs and ChallengeFinder.ico to", OUT)


if __name__ == "__main__":
    main()
