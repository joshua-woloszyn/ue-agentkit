"""Make the overlay window's pictures (7.3): every kind's animation, frame by frame, and the small still signs of the
list rows. They are drawn here once, with a real 2D library, and shipped as text, so the window itself only shows
pictures (it has no drawing library: Python's standard library and Tk only).

Usage (a maintainer's machine, not the kit's users):
    python3 tools/art/build_art.py TREE            writes TREE/content/runtime/art/overlay_art_*.txt
    python3 tools/art/build_art.py TREE --check    makes them again in memory and fails if a file differs
Needs: skia-python, numpy and Pillow (pip install skia-python numpy pillow). The drawing itself is in style.py
(the tile, the glow, the shadow, the colours), icons.py (one function per kind, with its loop length) and minis.py
(the small signs). Change those, run this, run the tests (tools/run_tests.sh), and ship.

The files: overlay_art_64.txt, overlay_art_96.txt and overlay_art_128.txt hold the animations at those tile sizes
(the window picks the nearest one for its scale); overlay_art_small.txt holds the small signs at SMALL sizes. Each is
plain text: a first line that says what the file is, then for every picture a line "@<name> <frames> <size>" and one
line of base64. An animation is its frames side by side (frame i is the square at x = i * size), at FPS frames a
second, already laid on GROUND (the window's colour behind its headline, overlay.py's BG_TOP) and stored as a
zlib-compressed binary PPM: Tk reads that about two and a half times faster than a PNG, and a picture without
see-through pixels costs less to show. A small sign sits on the boxes' gradient, so it keeps its see-through edge:
a PNG with an alpha channel. The window reads only the lines of the kind it shows (Art in overlay.py).
"""
import base64
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FPS = 30
SIZES = (64, 96, 128)                       # tile sizes of the animations, in pixels
SMALL = (10, 12, 14, 16, 19, 22, 26, 30)    # tile sizes of the small signs
ORDER = ("read", "search", "edit", "build", "test", "editor", "vcs", "shell", "web", "plan", "delegate", "wait",
         "blocked", "think", "idle", "done", "say", "quiet")
GROUND = (0x1f, 0x24, 0x31)                 # the colour the animations are laid on: overlay.py's BG_TOP, "#1f2431"
HEAD = ("UE AgentKit overlay pictures (7.3). Made by tools/art/build_art.py from tools/art/*.py: do not edit by hand. "
        "Each picture: a line '@name frames size', then one line of base64 (an animation: zlib-compressed PPM of its "
        "frames side by side, on the window's colour; a small sign: PNG with alpha).")


def _png(arr):
    from PIL import Image
    b = io.BytesIO()
    Image.fromarray(arr).save(b, "PNG", optimize=True)
    return b.getvalue()


def _ppmz(arr):
    """RGBA laid on GROUND -> zlib-compressed binary PPM (P6)."""
    import zlib
    import numpy as np
    a = arr[:, :, 3:4].astype(np.float64) / 255.0
    rgb = (np.array(GROUND, np.float64) * (1 - a) + arr[:, :, :3].astype(np.float64) * a).round().clip(0, 255)
    h, w = rgb.shape[:2]
    return zlib.compress(b"P6\n%d %d\n255\n" % (w, h) + rgb.astype(np.uint8).tobytes(), 9)


def strip(name, S):
    import numpy as np
    from style import render
    from icons import ICONS, LOOP
    n = int(round(LOOP[name] * FPS))
    frames = [render(ICONS[name], name, S, i / float(n)) for i in range(n)]
    return n, frames[0].shape[0], _ppmz(np.concatenate(frames, axis=1))


def small(name, S):
    from minis import render_mini
    img = render_mini(name, S)
    return 1, img.shape[0], _png(img)


def _job(args):
    what, name, S = args
    n, px, data = (strip if what == "anim" else small)(name, S)
    return what, name, S, n, px, base64.b64encode(data).decode("ascii")


def build():
    """{file name: text} for every art file."""
    from multiprocessing import Pool
    jobs = [("anim", n, S) for S in SIZES for n in ORDER] + [("small", n, S) for S in SMALL for n in ORDER]
    with Pool() as pool:
        done = pool.map(_job, jobs)
    files = {}
    for S in SIZES:
        lines = [HEAD, "size %d fps %d" % (S, FPS)]
        for what, name, size, n, px, b64 in done:
            if what == "anim" and size == S:
                lines += ["@%s %d %d" % (name, n, px), b64]
        files["overlay_art_%d.txt" % S] = "\n".join(lines) + "\n"
    lines = [HEAD, "small %s" % " ".join(str(z) for z in SMALL)]
    for what, name, size, n, px, b64 in done:
        if what == "small":
            lines += ["@%s_%d %d %d" % (name, size, n, px), b64]
    files["overlay_art_small.txt"] = "\n".join(lines) + "\n"
    return files


def main(argv):
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    out = os.path.join(argv[0], "content", "runtime", "art")
    files = build()
    if "--check" in argv:
        bad = [f for f, text in files.items()
               if not os.path.isfile(os.path.join(out, f)) or open(os.path.join(out, f)).read() != text]
        print("art: %s" % ("differs: " + ", ".join(bad) if bad else "the files match their source"))
        return 1 if bad else 0
    os.makedirs(out, exist_ok=True)
    for f, text in sorted(files.items()):
        with open(os.path.join(out, f), "w", newline="\n") as fh:
            fh.write(text)
        print("wrote %s (%d bytes)" % (os.path.join(out, f), len(text)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
