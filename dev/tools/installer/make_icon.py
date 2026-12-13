"""9.0: the app's icon file (app.ico) for UE AgentKit.exe and the installer: the window's own icon
(overlay.app_icon_pixels, the dark tile with a dot and two lines) at 16 to 256 pixels, each a PNG inside the .ico
(Windows Vista and newer read those).

Usage: python3 -I make_icon.py OVERLAY_PY OUT_ICO"""
import importlib.util
import struct
import sys

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def overlay(path):
    spec = importlib.util.spec_from_file_location("uak_icon_overlay", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ico(ov, sizes=SIZES):
    pngs = [ov.png_argb(n, ov.app_icon_pixels(n)) for n in sizes]
    head = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries, data = b"", b""
    for n, png in zip(sizes, pngs):
        side = 0 if n >= 256 else n
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return head + entries + data


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    with open(argv[2], "wb") as f:
        f.write(ico(overlay(argv[1])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
