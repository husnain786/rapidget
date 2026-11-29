"""Paths and user settings."""

import json
import os
import shutil
import sys
import threading
from pathlib import Path

if sys.platform == "win32":
    DATA_DIR = CONFIG_DIR = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "RapidGet"
else:
    DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "rapidget"
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "rapidget"
STATE_FILE = DATA_DIR / "downloads.json"
SETTINGS_FILE = CONFIG_DIR / "settings.json"


def _default_download_dir() -> str:
    if sys.platform != "win32":
        # Same lookup as xdg-user-dir, which handles localized folder names.
        user_dirs = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
        try:
            for line in user_dirs.read_text().splitlines():
                if line.startswith("XDG_DOWNLOAD_DIR="):
                    value = line.split("=", 1)[1].strip().strip('"')
                    path = value.replace("$HOME", str(Path.home()))
                    if path.rstrip("/") != str(Path.home()):
                        return path
        except OSError:
            pass
    return str(Path.home() / "Downloads")


DEFAULTS = {
    "download_dir": _default_download_dir(),
    "categorize": True,          # sort into Videos/Documents/Music/... sub-folders
    "connections": 8,            # parallel connections per file
    "max_active": 3,             # downloads running at the same time
    "notify_on_complete": True,
    "browser_capture": True,     # accept downloads sent by the browser extension
    "confirm_downloads": True,   # show the "Download File Info" window for browser downloads
    "auto_update_ytdlp": True,   # fetch new yt-dlp releases from PyPI into DATA_DIR
    "check_app_updates": True,   # Windows build only; apt updates the Linux one
    "update_remind_after": 0,    # unix time; "Remind Me Later" pushes it 3 days ahead
    "seed_mode": "stop",         # after a torrent finishes: "stop", "ratio" or "forever"
    "seed_ratio": 1.0,
    "torrent_down_limit": 0,     # KB/s, 0 = unlimited
    "torrent_up_limit": 0,
    "schedule_start": False,
    "schedule_start_time": "02:00",
    "schedule_days": [0, 1, 2, 3, 4, 5, 6],   # Monday = 0
    "schedule_stop": False,
    "schedule_stop_time": "07:00",
    "queue_done_action": "nothing",  # "nothing", "quit", "sleep" or "shutdown"
}


class Settings:
    def __init__(self):
        self._lock = threading.Lock()
        self._data = dict(DEFAULTS)
        try:
            with open(SETTINGS_FILE) as f:
                self._data.update(json.load(f))
        except (OSError, ValueError):
            pass

    def __getitem__(self, key):
        with self._lock:
            return self._data[key]

    def __setitem__(self, key, value):
        with self._lock:
            self._data[key] = value
        self.save()

    def save(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with self._lock:
            data = dict(self._data)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, SETTINGS_FILE)


def ffmpeg_path():
    found = shutil.which("ffmpeg")
    if found or sys.platform != "win32":
        return found
    app_dir = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    for d in (app_dir, app_dir.parent):
        if (d / "ffmpeg.exe").is_file():
            return str(d / "ffmpeg.exe")
    return None


def js_runtimes():
    """JS runtimes yt-dlp may use to solve YouTube challenges."""
    rt = {}
    for name in ("deno", "node", "bun"):
        if shutil.which(name):
            rt[name] = {}
    return rt
