"""Raise and focus windows under XWayland.

Mutter ignores focus requests from background Wayland clients, so RapidGet runs
on XWayland and sends the same EWMH messages as `wmctrl -a`.
"""

import ctypes
import os

_lib = None
_dpy = None


class _ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                ("message_type", ctypes.c_ulong), ("format", ctypes.c_int),
                ("data", ctypes.c_long * 5)]


class _XEvent(ctypes.Union):
    _fields_ = [("xclient", _ClientMessage), ("pad", ctypes.c_long * 24)]


def _display():
    global _lib, _dpy
    if _dpy is None:
        _lib = ctypes.CDLL("libX11.so.6")
        _lib.XOpenDisplay.restype = ctypes.c_void_p
        _lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        _lib.XDefaultRootWindow.restype = ctypes.c_ulong
        _lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        _lib.XInternAtom.restype = ctypes.c_ulong
        _lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        _lib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long,
                                    ctypes.POINTER(_XEvent)]
        _lib.XFlush.argtypes = [ctypes.c_void_p]
        _dpy = _lib.XOpenDisplay(None)
    return _dpy


def _send(dpy, xid, name, data):
    ev = _XEvent()
    ev.xclient.type = 33                      # ClientMessage
    ev.xclient.send_event = 1
    ev.xclient.window = xid
    ev.xclient.message_type = _lib.XInternAtom(dpy, name.encode(), 0)
    ev.xclient.format = 32
    for i, v in enumerate(data):
        ev.xclient.data[i] = v
    mask = (1 << 19) | (1 << 20)              # SubstructureNotify | SubstructureRedirect
    _lib.XSendEvent(dpy, _lib.XDefaultRootWindow(dpy), 0, mask, ctypes.byref(ev))


def bring_to_front(window, keep_above=True):
    """Raise + focus a mapped Gtk.Window. Does nothing outside X11."""
    try:
        import gi
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11
        surface = window.get_surface()
        if not isinstance(surface, GdkX11.X11Surface):
            return False
        xid = surface.get_xid()
        now = GdkX11.x11_get_server_time(surface)
        dpy = _display()
        if not dpy:
            return False
        if keep_above:
            above = _lib.XInternAtom(dpy, b"_NET_WM_STATE_ABOVE", 0)
            _send(dpy, xid, "_NET_WM_STATE", [1, above, 0, 2, 0])   # add, source = pager
        _send(dpy, xid, "_NET_ACTIVE_WINDOW", [2, now, 0, 0, 0])    # source = pager
        _lib.XFlush(dpy)
        return True
    except Exception:  # noqa: BLE001 - raising is best effort
        return False


def prefer_x11():
    """Use XWayland on Wayland sessions (call before GTK is imported)."""
    if os.environ.get("RAPIDGET_WAYLAND") == "1":
        return
    if os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
        os.environ.setdefault("GDK_BACKEND", "x11")
