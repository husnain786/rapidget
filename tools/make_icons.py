"""Render the RapidGet icon (PNG) for the app and the browser extension."""

import math
import os

import cairo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def draw(size, path):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    c = cairo.Context(s)
    c.scale(size / 128, size / 128)

    # rounded square with blue gradient
    r, x, y, w, h = 28, 6, 6, 116, 116
    c.new_sub_path()
    c.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    c.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    c.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    c.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    c.close_path()
    g = cairo.LinearGradient(0, 6, 0, 122)
    g.add_color_stop_rgb(0, 0.29, 0.56, 0.98)
    g.add_color_stop_rgb(1, 0.10, 0.37, 0.82)
    c.set_source(g)
    c.fill()

    # white down arrow
    c.set_source_rgb(1, 1, 1)
    c.move_to(54, 24)
    c.line_to(74, 24)
    c.line_to(74, 62)
    c.line_to(92, 62)
    c.line_to(64, 92)
    c.line_to(36, 62)
    c.line_to(54, 62)
    c.close_path()
    c.fill()

    # tray bar
    c.set_line_width(10)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.move_to(32, 104)
    c.line_to(96, 104)
    c.stroke()

    os.makedirs(os.path.dirname(path), exist_ok=True)
    s.write_to_png(path)


if __name__ == "__main__":
    for n in (16, 32, 48, 128):
        draw(n, os.path.join(ROOT, "extension", "icons", f"{n}.png"))
    for n in (16, 32, 48, 64, 128, 256):
        draw(n, os.path.join(ROOT, "data", "icons", "hicolor", f"{n}x{n}", "apps", "rapidget.png"))
    print("icons written")
