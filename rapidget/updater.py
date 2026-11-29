"""Self-update for the Windows build from GitHub releases. On Linux apt does this."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass

from . import VERSION

RELEASES_URL = "https://api.github.com/repos/husnain786/rapidget/releases/latest"
REMIND_DELAY = 3 * 24 * 3600
INSTALLER_NAME = re.compile(r"RapidGet-Setup-[\w.]+\.exe")


class Cancelled(Exception):
    pass


@dataclass
class Release:
    version: str
    notes: str
    page: str
    name: str
    url: str
    size: int
    sha256: str | None
    sha256_url: str | None


def supported():
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def vtuple(v):
    try:
        return tuple(int(x) for x in v.removeprefix("v").split("."))
    except (AttributeError, ValueError):
        return ()


def parse(data):
    """The installer release described by a GitHub releases API object, or None."""
    if data.get("draft") or data.get("prerelease") or not vtuple(data.get("tag_name")):
        return None
    assets = {a["name"]: a for a in data.get("assets") or []}
    name = next((n for n in assets if INSTALLER_NAME.fullmatch(n)), None)
    if not name:
        return None
    asset = assets[name]
    digest = asset.get("digest") or ""
    sums = assets.get(name + ".sha256")
    return Release(
        version=data["tag_name"].removeprefix("v"),
        notes=data.get("body") or "",
        page=data.get("html_url") or "",
        name=name,
        url=asset["browser_download_url"],
        size=int(asset.get("size") or 0),
        sha256=digest.removeprefix("sha256:") if digest.startswith("sha256:") else None,
        sha256_url=sums["browser_download_url"] if sums else None,
    )


def _open(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": f"RapidGet/{VERSION}",
                                               "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def check(url=RELEASES_URL, current=VERSION):
    """The newer release, or None when this version is the latest."""
    with _open(url, 30) as r:
        release = parse(json.load(r))
    if release and vtuple(release.version) > vtuple(current):
        return release
    return None


def download(release, progress=None, cancelled=lambda: False, folder=None):
    """Fetch the installer and verify its SHA-256. Returns the local path."""
    expected = release.sha256
    if not expected and release.sha256_url:
        with _open(release.sha256_url, 30) as r:
            expected = r.read().decode().split()[0]
    if not expected:
        raise ValueError("the release has no checksum")

    path = os.path.join(folder or tempfile.gettempdir(), release.name)
    part = path + ".part"
    digest = hashlib.sha256()
    try:
        with _open(release.url, 60) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or release.size or 0)
            done = 0
            while chunk := r.read(1 << 16):
                if cancelled():
                    raise Cancelled()
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if digest.hexdigest() != expected.lower():
            raise ValueError("the download is damaged (checksum mismatch)")
        os.replace(part, path)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    return path


def install(path):
    """Start the installer on its own. The caller must quit right away so no files are locked."""
    # /LAUNCH=1 makes the installer start RapidGet again when it is done (see rapidget.iss).
    subprocess.Popen([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/LAUNCH=1"],
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                     close_fds=True)
