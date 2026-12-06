"""Draws the Manager Hub icon: the tools' emblem (crossed swords behind a shield) with a HUB banner across the bottom.

Run:  python make_hub_icon.py
Writes assets/ManagerHub.ico (used by the desktop shortcut) and assets/hub_logo_256.png.  Pure Python, no packages: it
reuses the rasterizer in ChallengeFinder/make_logo.py.  Edit `banner()` to change the lettering.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "ChallengeFinder"))
import make_logo as L  # noqa: E402

OUT = os.path.join(HERE, "assets")
INK = (34, 24, 20)            # banner face
LETTER = L.BONE


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def banner():
    shapes = []
    # ribbon tails behind the banner, with a swallow-tail notch
    for sign, edge in ((-1, 6), (1, 250)):
        inner = 40 if sign < 0 else 216
        notch = edge - sign * 14
        pts = [(inner, 184), (edge, 184), (notch, 212), (edge, 240), (inner, 240)]
        grown = [(inner, 179), (edge + sign * 4, 179), (notch + sign * 4, 212), (edge + sign * 4, 245), (inner, 245)]
        shapes.append((grown, L.OUTLINE))
        shapes.append((pts, L.BRASS_DK))
    # banner body: dark outline, brass frame, ink face
    shapes.append((rect(22, 170, 234, 246), L.OUTLINE))
    shapes.append((rect(26, 174, 230, 242), L.BRASS))
    shapes.append((rect(32, 180, 224, 236), INK))
    # block letters H U B, 36 tall, 10 stroke, 36 wide with 12 between
    top, bot, w, t = 190, 226, 38, 10
    x = 128 - (3 * w + 2 * 12) / 2.0
    mid0, mid1 = (top + bot) / 2 - t / 2, (top + bot) / 2 + t / 2
    # H
    shapes += [(rect(x, top, x + t, bot), LETTER), (rect(x + w - t, top, x + w, bot), LETTER),
               (rect(x, mid0, x + w, mid1), LETTER)]
    # U
    x += w + 12
    shapes += [(rect(x, top, x + t, bot), LETTER), (rect(x + w - t, top, x + w, bot), LETTER),
               (rect(x, bot - t, x + w, bot), LETTER)]
    # B
    x += w + 12
    shapes += [(rect(x, top, x + t, bot), LETTER), (rect(x, top, x + w - 4, top + t), LETTER),
               (rect(x, mid0, x + w - 2, mid1), LETTER), (rect(x, bot - t, x + w - 2, bot), LETTER),
               (rect(x + w - t - 2, top, x + w - 2, mid1), LETTER), (rect(x + w - t, mid0, x + w, bot), LETTER)]
    return shapes


_base_emblem = L.emblem


def hub_emblem():
    # the shield and swords from the shared emblem, then the banner on top
    return _base_emblem() + banner()


def main():
    L.emblem = hub_emblem
    os.makedirs(OUT, exist_ok=True)
    pngs = {s: L.png_bytes(s) for s in (16, 32, 48, 256)}
    with open(os.path.join(OUT, "ManagerHub.ico"), "wb") as f:
        f.write(L.ico_bytes(sorted(pngs.items())))
    with open(os.path.join(OUT, "hub_logo_256.png"), "wb") as f:
        f.write(pngs[256])
    print("wrote ManagerHub.ico and hub_logo_256.png to", OUT)


if __name__ == "__main__":
    main()
