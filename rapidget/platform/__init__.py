"""OS integration: window raising, autostart, opening files, notifications."""

import sys

if sys.platform == "win32":
    from .windows import (autostart_enabled, end_startup, notify, open_file, raise_window,  # noqa: F401
                          set_autostart, set_tray, show_in_folder)
else:
    from .linux import (autostart_enabled, end_startup, notify, open_file, raise_window,  # noqa: F401
                        set_autostart, set_tray, show_in_folder)
