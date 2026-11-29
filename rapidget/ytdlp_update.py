"""Keep yt-dlp current without touching the read-only install.

Sites change often and an old yt-dlp stops working within weeks, so the newest
release from PyPI is unpacked into the user's data dir. video.py prefers it over
the bundled copy whenever it is newer.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from .config import DATA_DIR

FROZEN = getattr(sys, "frozen", False)
# The Windows build ships yt-dlp as plain .py files in the bundle folder.
VENDOR = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent.parent / "vendor"
ROOT = DATA_DIR / "yt-dlp"
CURRENT = ROOT / "current"          # name of the active version directory
STAMP = ROOT / "last-check"
CHECK_EVERY = 24 * 3600
KEEP = 2

_started = False


def _vtuple(v):
    try:
        return tuple(int(x) for x in v.split("."))
    except (AttributeError, ValueError):
        return ()


def _read_version(path):
    try:
        text = path.read_text()
    except OSError:
        return None
    m = re.search(r"^__version__\b.*?['\"]([\w.]+)['\"]", text, re.M)
    return m.group(1) if m else None


def bundled_version():
    return _read_version(VENDOR / "yt_dlp" / "version.py")


def active_dir():
    """The downloaded copy to put on sys.path, or None to use the bundled one."""
    try:
        name = CURRENT.read_text().strip()
    except OSError:
        return None
    path = ROOT / name
    if not _vtuple(name) or not (path / "yt_dlp").is_dir():
        return None
    if _vtuple(name) <= _vtuple(bundled_version()):
        return None
    return path


def _get_json(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def _wheel(release):
    for f in release["urls"]:
        if f["filename"].endswith("-py3-none-any.whl") and not f.get("yanked"):
            return f
    return None


def _ejs_pin(info):
    # yt-dlp pins the exact yt-dlp-ejs (YouTube challenge solver) it was tested with
    for req in info.get("requires_dist") or []:
        m = re.match(r"yt-dlp-ejs\s*==\s*([\w.]+)\s*;.*extra\s*==\s*['\"]default['\"]", req)
        if m:
            return m.group(1)
    return None


def _unpack(wheel, dest, top):
    with tempfile.TemporaryFile() as tmp:
        digest = hashlib.sha256()
        with urllib.request.urlopen(wheel["url"], timeout=120) as r:
            while chunk := r.read(1 << 16):
                digest.update(chunk)
                tmp.write(chunk)
        if digest.hexdigest() != wheel["digests"]["sha256"]:
            raise ValueError(f"checksum mismatch for {wheel['filename']}")
        tmp.seek(0)
        with zipfile.ZipFile(tmp) as z:
            for m in z.infolist():
                if m.filename.split("/", 1)[0] == top:
                    z.extract(m, dest)


def import_check(args):
    """Entry point for the frozen app's --check-ytdlp <version> [dir]. Returns an exit code."""
    expected, *paths = args
    sys.path[:0] = [p for p in paths if p]
    try:
        import yt_dlp
        import yt_dlp_ejs  # noqa: F401
    except Exception:  # noqa: BLE001
        return 1
    return 0 if yt_dlp.version.__version__ == expected else 1


def _imports(path, expected):
    if FROZEN:
        # sys.executable is RapidGet.exe here, so ask it to run the check instead of Qt
        cmd = [sys.executable, "--check-ytdlp", expected, str(path)]
    else:
        code = ("import sys; sys.path[:0] = sys.argv[1:3]; import yt_dlp, yt_dlp_ejs; "
                "sys.exit(yt_dlp.version.__version__ != sys.argv[3])")
        cmd = [sys.executable, "-I", "-c", code, str(path), str(VENDOR), expected]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=120).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _prune(keep_name):
    versions = sorted((p for p in ROOT.iterdir() if p.is_dir() and _vtuple(p.name)),
                      key=lambda p: _vtuple(p.name), reverse=True)
    for p in versions[KEEP:]:
        if p.name != keep_name:
            shutil.rmtree(p, ignore_errors=True)
    for p in ROOT.glob(".new-*"):
        shutil.rmtree(p, ignore_errors=True)


def update(force=False):
    """Install a newer yt-dlp if PyPI has one. Returns its version, or None."""
    ROOT.mkdir(parents=True, exist_ok=True)
    if not force:
        try:
            if time.time() - STAMP.stat().st_mtime < CHECK_EVERY:
                return None
        except OSError:
            pass

    release = _get_json("https://pypi.org/pypi/yt-dlp/json")
    STAMP.touch()
    latest = release["info"]["version"]
    current = active_dir()
    if _vtuple(latest) <= _vtuple(current.name if current else bundled_version()):
        return None
    wheel = _wheel(release)
    if not wheel:
        return None

    work = Path(tempfile.mkdtemp(prefix=".new-", dir=ROOT))
    try:
        _unpack(wheel, work, "yt_dlp")
        pin = _ejs_pin(release["info"])
        if pin and pin != _read_version(VENDOR / "yt_dlp_ejs" / "_version.py"):
            ejs = _wheel(_get_json(f"https://pypi.org/pypi/yt-dlp-ejs/{pin}/json"))
            if not ejs:
                raise ValueError(f"no wheel for yt-dlp-ejs {pin}")
            _unpack(ejs, work, "yt_dlp_ejs")
        if not _imports(work, latest):
            raise RuntimeError(f"yt-dlp {latest} failed to import")
        final = ROOT / latest
        shutil.rmtree(final, ignore_errors=True)
        work.rename(final)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise

    tmp = CURRENT.with_suffix(".tmp")
    tmp.write_text(latest)
    os.replace(tmp, CURRENT)
    _prune(latest)
    return latest


def start_background(delay=30):
    """Check now and then once a day. A new version is used from the next start."""
    global _started
    if _started:
        return
    _started = True

    def loop():
        time.sleep(delay)
        while True:
            try:
                update()
            except Exception as e:  # noqa: BLE001 - offline or a bad release: keep the current copy
                print(f"rapidget: yt-dlp update failed: {e}", file=sys.stderr)
            time.sleep(6 * 3600)

    threading.Thread(target=loop, name="yt-dlp-update", daemon=True).start()
