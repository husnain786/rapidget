"""Linux desktop integration (GNOME first, but nothing here is GNOME-only)."""

import ctypes
import os
import re
import shutil

import shiboken6
from PySide6.QtCore import SLOT, QObject, QProcess, QUrl, Slot
from PySide6.QtDBus import QDBus, QDBusConnection, QDBusMessage
from PySide6.QtGui import QDesktopServices, QGuiApplication

from .. import APP_NAME

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AUTOSTART_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                              "autostart", "rapidget.desktop")
SYSTEM_AUTOSTART = "/etc/xdg/autostart/rapidget.desktop"

_NOTIFY_SERVICE = "org.freedesktop.Notifications"
_NOTIFY_PATH = "/org/freedesktop/Notifications"


class _ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                ("message_type", ctypes.c_ulong), ("format", ctypes.c_int),
                ("data", ctypes.c_long * 5)]


class _PropertyEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                ("atom", ctypes.c_ulong), ("time", ctypes.c_ulong), ("state", ctypes.c_int)]


class _XEvent(ctypes.Union):
    _fields_ = [("xclient", _ClientMessage), ("xproperty", _PropertyEvent), ("pad", ctypes.c_long * 24)]


_x11 = None
_dpy = None
_PROPERTY_CHANGE_MASK = 1 << 22


def _display():
    global _x11, _dpy
    if _dpy is None:
        lib = ctypes.CDLL("libX11.so.6")
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XInternAtom.restype = ctypes.c_ulong
        lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        lib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long,
                                   ctypes.POINTER(_XEvent)]
        lib.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
        lib.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        lib.XWindowEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long,
                                     ctypes.POINTER(_XEvent)]
        lib.XFlush.argtypes = [ctypes.c_void_p]
        _x11 = lib
        _dpy = lib.XOpenDisplay(None)
    return _dpy


def _server_time(dpy, xid):
    # Same trick as gdk_x11_get_server_time: a zero-length property append
    # makes the server send a PropertyNotify carrying its current time.
    # Event masks are per client, so this doesn't disturb Qt's own connection.
    atom = _x11.XInternAtom(dpy, b"_RAPIDGET_TIMESTAMP", 0)
    _x11.XSelectInput(dpy, xid, _PROPERTY_CHANGE_MASK)
    _x11.XChangeProperty(dpy, xid, atom, atom, 8, 2, b"", 0)   # PropModeAppend
    ev = _XEvent()
    _x11.XWindowEvent(dpy, xid, _PROPERTY_CHANGE_MASK, ctypes.byref(ev))
    _x11.XSelectInput(dpy, xid, 0)
    return ev.xproperty.time


def _send(dpy, xid, name, data):
    ev = _XEvent()
    ev.xclient.type = 33                      # ClientMessage
    ev.xclient.send_event = 1
    ev.xclient.window = xid
    ev.xclient.message_type = _x11.XInternAtom(dpy, name.encode(), 0)
    ev.xclient.format = 32
    for i, v in enumerate(data):
        ev.xclient.data[i] = v
    mask = (1 << 19) | (1 << 20)              # SubstructureNotify | SubstructureRedirect
    _x11.XSendEvent(dpy, _x11.XDefaultRootWindow(dpy), 0, mask, ctypes.byref(ev))


def raise_window(widget, keep_above=True):
    """Bring a shown top-level window to the front and focus it.

    Mutter ignores focus requests from background clients, so on X11 this
    sends the same EWMH messages as `wmctrl -a`, marked as coming from a pager.
    """
    widget.raise_()
    widget.activateWindow()
    if QGuiApplication.platformName() != "xcb":
        return False
    try:
        dpy = _display()
        if not dpy:
            return False
        xid = int(widget.winId())
        now = _server_time(dpy, xid)
        if keep_above:
            above = _x11.XInternAtom(dpy, b"_NET_WM_STATE_ABOVE", 0)
            _send(dpy, xid, "_NET_WM_STATE", [1, above, 0, 2, 0])   # add, source = pager
        _send(dpy, xid, "_NET_ACTIVE_WINDOW", [2, now, 0, 0, 0])
        _x11.XFlush(dpy)
        return True
    except Exception:  # noqa: BLE001 - raising is best effort
        return False


_libc = ctypes.CDLL(None)
_libc.getenv.restype = ctypes.c_char_p
_libc.getenv.argtypes = [ctypes.c_char_p]
_libc.unsetenv.argtypes = [ctypes.c_char_p]


def end_startup():
    """Finish the launch the tray host started when the tray icon was clicked.

    GNOME's tray extension opens a startup sequence (busy cursor) and hands its
    ID over through ProvideXdgActivationToken. Qt keeps that in the C
    environment but only uses it on Wayland, so on X11 the sequence is ended
    here with a startup-notification "remove" message.
    """
    token = _libc.getenv(b"XDG_ACTIVATION_TOKEN")
    if not token:
        return
    _libc.unsetenv(b"XDG_ACTIVATION_TOKEN")
    if QGuiApplication.platformName() != "xcb":
        return
    try:
        dpy = _display()
        if not dpy:
            return
        root = _x11.XDefaultRootWindow(dpy)
        value = token.decode(errors="replace").replace("\\", "\\\\").replace('"', '\\"')
        msg = f'remove: ID="{value}"'.encode() + b"\0"
        for i in range(0, len(msg), 20):
            ev = _XEvent()
            ev.xclient.type = 33                  # ClientMessage
            ev.xclient.send_event = 1
            ev.xclient.window = root
            name = b"_NET_STARTUP_INFO_BEGIN" if i == 0 else b"_NET_STARTUP_INFO"
            ev.xclient.message_type = _x11.XInternAtom(dpy, name, 0)
            ev.xclient.format = 8
            chunk = msg[i:i + 20]
            ctypes.memmove(ctypes.addressof(ev.xclient.data), chunk, len(chunk))
            _x11.XSendEvent(dpy, root, 0, _PROPERTY_CHANGE_MASK, ctypes.byref(ev))
        _x11.XFlush(dpy)
    except Exception:  # noqa: BLE001 - best effort
        pass


def autostart_enabled() -> bool:
    try:
        with open(AUTOSTART_FILE) as f:
            return "Hidden=true" not in f.read()
    except OSError:
        return os.path.exists(SYSTEM_AUTOSTART)


def set_autostart(enabled: bool):
    # A user file always wins over the system-wide one, so write Hidden=true to
    # turn off the .deb's /etc/xdg/autostart entry instead of just deleting ours.
    if not enabled and not os.path.exists(SYSTEM_AUTOSTART):
        try:
            os.remove(AUTOSTART_FILE)
        except OSError:
            pass
        return
    os.makedirs(os.path.dirname(AUTOSTART_FILE), exist_ok=True)
    launcher = os.path.join(PROJECT_DIR, "bin", "rapidget")
    with open(AUTOSTART_FILE, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=RapidGet\n"
                f"Exec={launcher} --background\nIcon=rapidget\n"
                "X-GNOME-Autostart-enabled=true\nNoDisplay=true\n"
                f"Hidden={'false' if enabled else 'true'}\n")


def open_file(path):
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def power_action(action):
    """action: "sleep" or "shutdown". logind allows both for the active local user."""
    return QProcess.startDetached("systemctl", ["suspend" if action == "sleep" else "poweroff"])[0]


def show_in_folder(path):
    if os.path.exists(path):
        msg = QDBusMessage.createMethodCall("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                                            "org.freedesktop.FileManager1", "ShowItems")
        msg.setArguments([[QUrl.fromLocalFile(path).toString()], ""])
        reply = QDBusConnection.sessionBus().call(msg, QDBus.CallMode.Block, 3000)
        if reply.type() != QDBusMessage.MessageType.ErrorMessage:
            return True
        path = os.path.dirname(path)
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def _gvariant_str(s):
    s = s.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
    return f"'{s}'"


class _Notifier(QObject):
    """Desktop notifications over org.freedesktop.Notifications.

    PySide6's QtDBus can't marshal the uint32 argument of Notify, so the call
    goes through gdbus; the click signals come back through QtDBus.
    """

    def __init__(self):
        super().__init__()
        self.tray = None
        self._actions = {}        # notification id -> {action key: callback}
        self._tags = {}           # tag -> notification id, so a newer one replaces it
        self._procs = set()
        self._gdbus = shutil.which("gdbus")
        bus = QDBusConnection.sessionBus()
        # Empty service: on GNOME 50 these signals come from gnome-shell, not
        # from the process that owns the org.freedesktop.Notifications name.
        for signal in ("ActionInvoked", "NotificationClosed"):
            bus.connect("", _NOTIFY_PATH, _NOTIFY_SERVICE, signal,
                        self, SLOT("on_signal(QDBusMessage)"))

    def notify(self, title, body="", on_click=None, buttons=(), tag=None):
        if not self._gdbus:
            if self.tray and self.tray.isVisible():
                self.tray.showMessage(title, body)
            return
        actions = {}
        keys = []
        if on_click:
            actions["default"] = on_click
            keys += ["default", "Open"]
        for i, (label, callback) in enumerate(buttons):
            actions[f"b{i}"] = callback
            keys += [f"b{i}", label]
        replaces = self._tags.get(tag, 0) if tag else 0
        # No desktop-entry hint: GNOME Shell 50 closes such notifications at once
        # (reason 2) for our app ID. App name and icon are passed separately.
        hints = "@a{sv} {}"
        args =["call", "--session", "--dest", _NOTIFY_SERVICE, "--object-path", _NOTIFY_PATH,
                "--method", f"{_NOTIFY_SERVICE}.Notify", "--",    # the -1 timeout isn't an option
                _gvariant_str(APP_NAME), str(replaces), _gvariant_str("rapidget"),
                _gvariant_str(title), _gvariant_str(body),
                "[" + ", ".join(_gvariant_str(k) for k in keys) + "]" if keys else "@as []",
                hints, "-1"]
        proc = QProcess(self)
        self._procs.add(proc)

        def finished(*_):
            if not shiboken6.isValid(proc):    # app is shutting down
                return
            out = bytes(proc.readAllStandardOutput()).decode(errors="replace")
            m = re.search(r"uint32 (\d+)", out)
            if m:
                nid = int(m.group(1))
                if actions:
                    self._actions[nid] = actions
                if tag:
                    self._tags[tag] = nid
            self._procs.discard(proc)
            proc.deleteLater()
        proc.finished.connect(finished)
        proc.start(self._gdbus, args)

    @Slot(QDBusMessage)
    def on_signal(self, msg):
        args = msg.arguments()
        if not args:
            return
        nid = int(args[0])
        if msg.member() == "ActionInvoked":
            callback = self._actions.get(nid, {}).get(str(args[1]))
            if callback:
                callback()
        else:
            self._actions.pop(nid, None)
            for tag, tid in list(self._tags.items()):
                if tid == nid:
                    del self._tags[tag]


_notifier = None


def _get_notifier():
    global _notifier
    if _notifier is None:
        _notifier = _Notifier()
    return _notifier


def set_tray(tray):
    _get_notifier().tray = tray


def notify(title, body="", on_click=None, buttons=(), tag=None):
    """on_click runs when the notification itself is clicked; buttons is [(label, callback)]."""
    _get_notifier().notify(title, body, on_click, buttons, tag)
