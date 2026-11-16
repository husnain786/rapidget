"""Icons: the app icon, painted toolbar/category icons, and theme icons with painted fallbacks.

Painted icons are drawn on a 24x24 grid by a QIconEngine, so they stay sharp
at any size and scale factor and look the same on every platform.
"""

import os

from PySide6.QtCore import QMimeDatabase, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QGuiApplication, QIcon, QIconEngine, QPainter, QPainterPath, QPalette,
                           QPen, QPixmap, QPolygonF, QTransform)

from ..utils import category_for

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP_ICON_DIR = os.path.join(PROJECT_DIR, "data", "icons", "hicolor")

BLUE = QColor("#2f7de1")
GREEN = QColor("#2ea44f")
AMBER = QColor("#f0a020")
ORANGE = QColor("#e8710a")
RED = QColor("#e5484d")
PURPLE = QColor("#8e5cd9")
VIOLET = QColor("#6e56cf")
PINK = QColor("#d6409f")
TEAL = QColor("#12a594")
BROWN = QColor("#c08a2c")
SLATE = QColor("#5f6b7a")
GREY = QColor("#8a8f98")
WHITE = QColor("#ffffff")


class _PaintedEngine(QIconEngine):
    def __init__(self, draw):
        super().__init__()
        self._draw = draw

    def paint(self, p, rect, mode, state):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(rect.width(), rect.height())
        p.translate(rect.x() + (rect.width() - side) / 2, rect.y() + (rect.height() - side) / 2)
        p.scale(side / 24, side / 24)
        if mode == QIcon.Mode.Disabled:
            p.setOpacity(0.35)
        p.setPen(Qt.PenStyle.NoPen)
        self._draw(p)
        p.restore()

    def pixmap(self, size, mode, state):
        pm = QPixmap(size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        self.paint(p, QRect(QPoint(0, 0), size), mode, state)
        p.end()
        return pm

    def scaledPixmap(self, size, mode, state, scale):
        pm = self.pixmap(QSize(round(size.width() * scale), round(size.height() * scale)), mode, state)
        pm.setDevicePixelRatio(scale)
        return pm

    def clone(self):
        return _PaintedEngine(self._draw)


def _fg():
    return QGuiApplication.palette().color(QPalette.ColorRole.WindowText)


def _pen(color, width=2.0):
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _disc(p, color):
    p.setBrush(color)
    p.drawEllipse(QRectF(1.5, 1.5, 21, 21))


def _poly(*pts):
    return QPolygonF([QPointF(x, y) for x, y in pts])


def _add(p):
    _disc(p, BLUE)
    p.setPen(_pen(WHITE, 2.4))
    p.drawLine(QPointF(12, 7), QPointF(12, 17))
    p.drawLine(QPointF(7, 12), QPointF(17, 12))


def _play_glyph(p, color=WHITE):
    p.setBrush(color)
    p.drawPolygon(_poly((9.5, 7), (17.5, 12), (9.5, 17)))


def _resume(p):
    _disc(p, GREEN)
    _play_glyph(p)


def _pause(p):
    _disc(p, AMBER)
    p.setBrush(WHITE)
    p.drawRoundedRect(QRectF(8, 7, 3, 10), 1, 1)
    p.drawRoundedRect(QRectF(13, 7, 3, 10), 1, 1)


def _pause_all(p):
    _disc(p, ORANGE)
    p.setBrush(WHITE)
    p.drawRoundedRect(QRectF(8, 8, 8, 8), 1.2, 1.2)


def _trash_shape(p, color):
    p.setBrush(color)
    p.drawRoundedRect(QRectF(4, 5, 16, 2.6), 1.2, 1.2)
    p.drawRoundedRect(QRectF(9.5, 3, 5, 2.5), 1, 1)
    body = QPainterPath()
    body.moveTo(5.8, 8.6)
    body.lineTo(18.2, 8.6)
    body.lineTo(17, 21)
    body.lineTo(7, 21)
    body.closeSubpath()
    p.drawPath(body)
    p.setPen(_pen(QColor(255, 255, 255, 170), 1.3))
    for x in (9.6, 12, 14.4):
        p.drawLine(QPointF(x, 11), QPointF(x, 18.5))
    p.setPen(Qt.PenStyle.NoPen)


def _delete(p):
    _trash_shape(p, RED)


def _delete_completed(p):
    _trash_shape(p, RED)
    p.setBrush(GREEN)
    p.setPen(_pen(QGuiApplication.palette().color(QPalette.ColorRole.Window), 1.2))
    p.drawEllipse(QRectF(12.5, 12.5, 11, 11))
    p.setPen(_pen(WHITE, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(_poly((15.3, 18.1), (17.4, 20.1), (20.8, 15.9)))


def _options(p):
    tooth = QPainterPath()
    tooth.addRoundedRect(QRectF(-2, -10.5, 4, 5), 1, 1)
    gear = QPainterPath()
    gear.addEllipse(QPointF(12, 12), 7.2, 7.2)
    for i in range(8):
        gear = gear.united(QTransform().translate(12, 12).rotate(i * 45).map(tooth))
    hole = QPainterPath()
    hole.addEllipse(QPointF(12, 12), 3.2, 3.2)
    p.setBrush(SLATE)
    p.drawPath(gear.subtracted(hole))


def _extension(p):
    piece = QPainterPath()
    piece.addRoundedRect(QRectF(3, 7, 14, 14), 2, 2)
    knob_top = QPainterPath()
    knob_top.addEllipse(QPointF(10, 6), 3, 3)
    knob_right = QPainterPath()
    knob_right.addEllipse(QPointF(18, 14), 3, 3)
    p.setBrush(PURPLE)
    p.drawPath(piece.united(knob_top).united(knob_right))


def _all(p):
    p.setBrush(BLUE)
    p.drawRoundedRect(QRectF(2.5, 13, 19, 8.5), 2.5, 2.5)
    p.setBrush(QColor(BLUE).lighter(135))
    p.drawPolygon(_poly((12, 15.5), (6.5, 9.5), (9.8, 9.5), (9.8, 2.5), (14.2, 2.5), (14.2, 9.5),
                        (17.5, 9.5)))


def _page(p, color, lines=True):
    path = QPainterPath()
    path.moveTo(5, 3)
    path.lineTo(14.5, 3)
    path.lineTo(19.5, 8)
    path.lineTo(19.5, 21)
    path.lineTo(5, 21)
    path.closeSubpath()
    p.setBrush(color)
    p.drawPath(path)
    p.setBrush(QColor(255, 255, 255, 120))
    p.drawPolygon(_poly((14.5, 3), (14.5, 8), (19.5, 8)))
    if lines:
        p.setPen(_pen(QColor(255, 255, 255, 220), 1.4))
        for y in (11.5, 14.5, 17.5):
            p.drawLine(QPointF(8, y), QPointF(16.5, y))
        p.setPen(Qt.PenStyle.NoPen)


def _documents(p):
    _page(p, BLUE)


def _other(p):
    _page(p, GREY, lines=False)


def _compressed(p):
    p.setBrush(BROWN)
    p.drawRoundedRect(QRectF(3, 7, 18, 14), 2, 2)
    p.setBrush(QColor(BROWN).lighter(125))
    p.drawRoundedRect(QRectF(2, 3.5, 20, 5), 1.5, 1.5)
    p.setBrush(WHITE)
    for y in (10, 13, 16):
        p.drawRect(QRectF(10.5, y, 3, 1.6))
    p.drawRoundedRect(QRectF(10, 17.5, 4, 2.5), 0.8, 0.8)


def _music(p):
    p.setBrush(PINK)
    p.drawEllipse(QRectF(3, 15, 7, 6))
    p.drawEllipse(QRectF(13, 13, 7, 6))
    p.drawPolygon(_poly((8.2, 18), (10, 18), (10, 7.2), (18.2, 5.2), (18.2, 16), (20, 16), (20, 2.5),
                        (8.2, 5.2)))


def _programs(p):
    p.setBrush(TEAL)
    p.drawRoundedRect(QRectF(2.5, 4, 19, 16), 2.5, 2.5)
    p.setBrush(QColor(255, 255, 255, 230))
    p.drawRoundedRect(QRectF(4.5, 8, 15, 10), 1, 1)
    p.setPen(_pen(TEAL, 1.6))
    p.drawPolyline(_poly((7, 10.5), (9.5, 13), (7, 15.5)))
    p.drawLine(QPointF(11, 15.5), QPointF(15, 15.5))


def _videos(p):
    p.setBrush(VIOLET)
    p.drawRoundedRect(QRectF(2, 4.5, 20, 15), 2.5, 2.5)
    p.setBrush(QColor(255, 255, 255, 90))
    for x in (3.5, 18.5):
        for y in (6.5, 10.75, 15):
            p.drawRect(QRectF(x, y, 2, 2.5))
    _play_glyph(p)


def _images(p):
    p.setBrush(GREEN)
    p.drawRoundedRect(QRectF(2.5, 4, 19, 16), 2.5, 2.5)
    p.setBrush(QColor(255, 255, 255, 230))
    p.drawEllipse(QRectF(14.5, 6.5, 4, 4))
    p.drawPolygon(_poly((4.5, 18), (9.5, 10.5), (13, 15), (15, 13), (19.5, 18)))


def _torrents(p):
    path = QPainterPath()
    path.moveTo(4, 3)
    path.lineTo(4, 12)
    path.arcTo(QRectF(4, 4, 16, 16), 180, 180)
    path.lineTo(20, 3)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(RED, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(SLATE)
    p.drawRect(QRectF(1.5, 2, 5, 4))
    p.drawRect(QRectF(17.5, 2, 5, 4))


def _list_lines(p, color):
    p.setPen(_pen(color, 2.2))
    for y in (6, 11, 16):
        p.drawLine(QPointF(3, y), QPointF(11, y))
    p.setPen(Qt.PenStyle.NoPen)


def _queue(p):
    _list_lines(p, SLATE)
    p.setBrush(GREEN)
    p.drawEllipse(QRectF(11, 9, 12, 12))
    p.setBrush(WHITE)
    p.drawPolygon(_poly((15.5, 12), (20, 15), (15.5, 18)))


def _queue_stop(p):
    _list_lines(p, SLATE)
    p.setBrush(RED)
    p.drawEllipse(QRectF(11, 9, 12, 12))
    p.setBrush(WHITE)
    p.drawRect(QRectF(14.5, 12.5, 5, 5))


def _scheduler(p):
    _disc(p, BLUE)
    p.setBrush(WHITE)
    p.drawEllipse(QRectF(4, 4, 16, 16))
    p.setPen(_pen(BLUE, 2.0))
    p.drawPolyline(_poly((12, 7), (12, 12), (15.5, 14)))


def _unfinished(p):
    p.setPen(_pen(AMBER, 2.4))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(3, 3, 18, 18))
    p.setPen(_pen(AMBER, 2.0))
    p.drawPolyline(_poly((12, 7), (12, 12), (15.5, 14)))


def _finished(p):
    _disc(p, GREEN)
    p.setPen(_pen(WHITE, 2.4))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(_poly((7.5, 12.5), (10.5, 15.5), (16.5, 9)))


def _folder(p):
    p.setBrush(QColor("#e0a526"))
    p.drawRoundedRect(QRectF(2, 4, 9, 5), 1.5, 1.5)
    p.setBrush(QColor("#f2bd3c"))
    p.drawRoundedRect(QRectF(2, 6.5, 20, 14), 2, 2)


def _copy(p):
    p.setPen(_pen(_fg(), 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(8.5, 8.5, 12, 12.5), 2, 2)
    p.drawPolyline(_poly((15.5, 5.5), (15.5, 4.8), (14.5, 3.5), (5, 3.5), (3.5, 5), (3.5, 15), (5, 16),
                         (5.5, 16)))


def _error(p):
    _disc(p, RED)
    p.setPen(_pen(WHITE, 2.6))
    p.drawLine(QPointF(12, 6.5), QPointF(12, 13.5))
    p.drawPoint(QPointF(12, 17.3))


def _warning(p):
    p.setBrush(AMBER)
    path = QPainterPath()
    path.moveTo(12, 2.5)
    path.lineTo(22.5, 20.5)
    path.lineTo(1.5, 20.5)
    path.closeSubpath()
    p.drawPath(path)
    p.setPen(_pen(QColor("#3a2a00"), 2.2))
    p.drawLine(QPointF(12, 9), QPointF(12, 14))
    p.drawPoint(QPointF(12, 17.5))


def _info(p):
    _disc(p, BLUE)
    p.setPen(_pen(WHITE, 2.4))
    p.drawLine(QPointF(12, 11), QPointF(12, 17))
    p.drawPoint(QPointF(12, 7.3))


_PAINTERS = {
    "add": _add, "resume": _resume, "pause": _pause, "pause-all": _pause_all, "delete": _delete,
    "delete-completed": _delete_completed, "options": _options, "extension": _extension,
    "all": _all, "Compressed": _compressed, "Documents": _documents, "Music": _music,
    "Programs": _programs, "Videos": _videos, "Images": _images, "Other": _other,
    "Torrents": _torrents, "queue": _queue, "queue-stop": _queue_stop, "scheduler": _scheduler,
    "unfinished": _unfinished, "finished": _finished, "folder": _folder, "copy": _copy,
    "error": _error, "warning": _warning, "info": _info,
}

# Generic icons where the desktop's own theme looks more at home.
_THEME_NAMES = {"folder": "folder-open", "copy": "edit-copy"}

_cache = {}


def icon(name):
    if name not in _cache:
        fallback = QIcon(_PaintedEngine(_PAINTERS[name]))
        theme = _THEME_NAMES.get(name)
        _cache[name] = QIcon.fromTheme(theme, fallback) if theme and QIcon.hasThemeIcon(theme) else fallback
    return _cache[name]


_mime_db = None
_file_cache = {}


def file_icon(filename, category=None):
    """Icon for a file name: the theme's MIME icon if there is one, else a category icon."""
    category = category or category_for(filename or "")
    ext = filename.rsplit(".", 1)[-1].lower() if filename and "." in filename else ""
    key = (ext, category)
    if key not in _file_cache:
        global _mime_db
        _mime_db = _mime_db or QMimeDatabase()
        result = None
        mime = _mime_db.mimeTypeForFile(filename or "", QMimeDatabase.MatchMode.MatchExtension)
        if ext and not mime.isDefault():
            for name in (mime.iconName(), mime.genericIconName()):
                if QIcon.hasThemeIcon(name):
                    result = QIcon.fromTheme(name)
                    break
        _file_cache[key] = result or icon(category if category in _PAINTERS else "Other")
    return _file_cache[key]


def app_icon():
    ic = QIcon()
    for size in (16, 32, 48, 64, 128, 256):
        path = os.path.join(APP_ICON_DIR, f"{size}x{size}", "apps", "rapidget.png")
        if os.path.exists(path):
            ic.addFile(path)
    return ic if not ic.isNull() else icon("all")
