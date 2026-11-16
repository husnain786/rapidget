"""Windows desktop integration."""

import ctypes
import os
import subprocess
import sys
import winreg
from ctypes import wintypes

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "RapidGet"
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_HWND_TOPMOST = wintypes.HWND(-1)
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_SHOWWINDOW = 0x0040
_SW_RESTORE = 9

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
_user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, wintypes.UINT]
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.IsIconic.argtypes = [wintypes.HWND]
_user32.BringWindowToTop.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.SetFocus.argtypes = [wintypes.HWND]

_tray = None
_on_message_click = None


def raise_window(widget, keep_above=True):
    """Bring a shown top-level window to the front and focus it.

    Windows only lets the foreground thread change the foreground window, so
    attach to that thread's input queue for the duration of the call.
    """
    widget.raise_()
    widget.activateWindow()
    hwnd = wintypes.HWND(int(widget.winId()))
    fg_thread = _user32.GetWindowThreadProcessId(_user32.GetForegroundWindow(), None)
    own_thread = _kernel32.GetCurrentThreadId()
    attached = bool(fg_thread and fg_thread != own_thread
                    and _user32.AttachThreadInput(fg_thread, own_thread, True))
    try:
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, _SW_RESTORE)
        if keep_above:
            _user32.SetWindowPos(hwnd, _HWND_TOPMOST, 0, 0, 0, 0,
                                 _SWP_NOMOVE | _SWP_NOSIZE | _SWP_SHOWWINDOW)
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
        _user32.SetFocus(hwnd)
    finally:
        if attached:
            _user32.AttachThreadInput(fg_thread, own_thread, False)
    return True


def end_startup():
    """Tray clicks don't start a launch sequence on Windows, so there is nothing to end."""


def _launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    bootstrap = (f"import sys, runpy; sys.path.insert(0, r'{PROJECT_DIR}'); "
                 "sys.argv[1:] = ['--background']; runpy.run_module('rapidget', run_name='__main__')")
    return f'"{pythonw}" -c "{bootstrap}"'


def autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
        return True
    except OSError:
        return False


def set_autostart(enabled: bool):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except OSError:
                pass


def open_file(path):
    try:
        os.startfile(path)
        return True
    except OSError:
        return False


def power_action(action):
    """action: "sleep" or "shutdown"."""
    try:
        if action == "sleep":
            ctypes.WinDLL("powrprof").SetSuspendState(False, True, False)
        else:
            subprocess.Popen(["shutdown", "/s", "/t", "0"])
        return True
    except OSError:
        return False


def show_in_folder(path):
    path = os.path.normpath(path)
    if os.path.exists(path):
        subprocess.Popen(f'explorer /select,"{path}"')
    elif os.path.isdir(os.path.dirname(path)):
        os.startfile(os.path.dirname(path))
    else:
        return False
    return True


def _message_clicked():
    if _on_message_click:
        _on_message_click()


def set_tray(tray):
    global _tray
    _tray = tray
    if tray is not None:
        tray.messageClicked.connect(_message_clicked)


def notify(title, body="", on_click=None, buttons=(), tag=None):
    """Balloon/toast through the tray icon. Buttons aren't supported there, so
    only on_click is kept, for the most recent message."""
    global _on_message_click
    if _tray is None or not _tray.isVisible():
        return
    _on_message_click = on_click
    _tray.showMessage(title, body, _tray.icon(), 6000)
