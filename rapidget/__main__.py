import os
import sys


def _choose_backend():
    # GNOME won't let a background Wayland client raise its windows, so run on
    # XWayland where the popup can be brought to the front (platform/linux.py).
    if sys.platform == "win32" or os.environ.get("RAPIDGET_WAYLAND") == "1":
        return
    if os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
        if os.environ.get("QT_QPA_PLATFORM", "wayland").startswith("wayland"):
            os.environ["QT_QPA_PLATFORM"] = "xcb"
    # WM_CLASS instance name; GNOME uses it to match windows to the .desktop file.
    os.environ.setdefault("RESOURCE_NAME", "io.github.rapidget.RapidGet")


_choose_backend()   # must run before Qt is imported

from .app import main  # noqa: E402

sys.exit(main())
