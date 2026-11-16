"""File checksums: verify a download and find the checksum a server publishes next to it."""

import hashlib
import os
import re
import urllib.parse
import urllib.request

ALGORITHMS = {32: "md5", 40: "sha1", 64: "sha256", 128: "sha512"}
AUTO_CHECK_EXTENSIONS = ("iso", "img")
SUM_FILES = ("SHA256SUMS", "SHA256SUMS.txt", "sha256sum.txt", "SHA256SUM")
CHUNK = 4 * 1024 * 1024
_HEX = re.compile(r"^[0-9a-f]+$")


def normalize(text):
    """Clean a pasted checksum. Returns None if empty; raises ValueError if it isn't one."""
    value = re.sub(r"\s+", "", (text or "")).lower()
    if ":" in value:
        value = value.split(":", 1)[1]
    if not value:
        return None
    if len(value) not in ALGORITHMS or not _HEX.match(value):
        raise ValueError("Paste an MD5, SHA-1, SHA-256 or SHA-512 checksum (letters a-f and digits only)")
    return value


def algorithm_name(digest):
    return ALGORITHMS.get(len(digest or ""), "sha256").upper().replace("SHA", "SHA-")


def verify_file(path, expected, progress=None):
    """Hash the file with the algorithm that matches the expected digest; returns the hex digest."""
    h = hashlib.new(ALGORITHMS[len(expected)])
    total = os.path.getsize(path) or 1
    done = 0
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done / total)
    return h.hexdigest()


def wants_auto_check(filename):
    return filename.rsplit(".", 1)[-1].lower() in AUTO_CHECK_EXTENSIONS if "." in filename else False


def _fetch_small(url, headers, limit=1024 * 1024):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read(limit).decode("utf-8", "replace")


def find_published(url, filename, headers=None):
    """Look for SHA256SUMS or <file>.sha256 in the same folder on the server.

    Returns (digest, name of the checksum file) or None.
    """
    headers = {k: v for k, v in (headers or {}).items() if k.lower() in ("user-agent", "referer", "cookie")}
    base = url.split("?", 1)[0].rsplit("/", 1)[0] + "/"
    remote_name = urllib.parse.unquote(url.split("?", 1)[0].rsplit("/", 1)[-1]) or filename
    names = {filename, remote_name}
    for sums in SUM_FILES:
        try:
            text = _fetch_small(base + sums, headers)
        except (OSError, ValueError):
            continue
        for line in text.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and len(parts[0]) == 64 and _HEX.match(parts[0].lower()):
                if parts[1].lstrip("*").strip() in names:
                    return parts[0].lower(), sums
    try:
        text = _fetch_small(base + urllib.parse.quote(remote_name) + ".sha256", headers, 4096)
    except (OSError, ValueError):
        return None
    token = (text.split() or [""])[0].lower()
    if len(token) == 64 and _HEX.match(token):
        return token, remote_name + ".sha256"
    return None
