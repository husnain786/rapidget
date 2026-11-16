"""Paths and user settings."""

import json
import os
import shutil
import threading
from pathlib import Path

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "rapidget"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "rapidget"
STATE_FILE = DATA_DIR / "downloads.json"
SETTINGS_FILE = CONFIG_DIR / "settings.json"


def _default_download_dir() -> str:
    try:
        from gi.repository import GLib

        d = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        if d:
            return d
    except Exception:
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
    return shutil.which("ffmpeg")


def js_runtimes():
    """JS runtimes yt-dlp may use to solve YouTube challenges."""
    rt = {}
    for name in ("deno", "node", "bun"):
        if shutil.which(name):
            rt[name] = {}
    return rt
