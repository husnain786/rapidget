"""Small helpers: sizes, file names, categories."""

import mimetypes
import os
import re
from email.message import Message
from urllib.parse import unquote, urlparse

CATEGORIES = {
    "Videos": {"mp4", "mkv", "webm", "avi", "mov", "flv", "wmv", "m4v", "3gp", "ts", "mpg", "mpeg"},
    "Music": {"mp3", "m4a", "aac", "flac", "wav", "ogg", "opus", "wma"},
    "Documents": {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp",
                  "txt", "rtf", "epub", "csv", "md"},
    "Compressed": {"zip", "rar", "7z", "tar", "gz", "bz2", "xz", "zst", "tgz", "iso", "img"},
    "Programs": {"deb", "rpm", "appimage", "run", "sh", "exe", "msi", "flatpakref", "snap", "apk"},
    "Images": {"jpg", "jpeg", "png", "gif", "webp", "svg", "bmp", "tiff", "heic"},
}

CATEGORY_ICONS = {
    "Videos": "video-x-generic-symbolic",
    "Music": "audio-x-generic-symbolic",
    "Documents": "x-office-document-symbolic",
    "Compressed": "package-x-generic-symbolic",
    "Programs": "application-x-executable-symbolic",
    "Images": "image-x-generic-symbolic",
    "Other": "text-x-generic-symbolic",
}


def category_for(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    return "Other"


def human_size(n) -> str:
    if n is None:
        return "?"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_time(seconds) -> str:
    if seconds is None or seconds < 0 or seconds > 99 * 3600:
        return "--:--"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


_BAD_CHARS = re.compile(r'[\x00-\x1f/\\:*?"<>|]+')


def sanitize_filename(name: str, fallback: str = "download") -> str:
    name = _BAD_CHARS.sub("_", name).strip(" .")
    if not name:
        name = fallback
    # keep it under typical 255-byte limit, preserving the extension
    while len(name.encode()) > 240:
        base, dot, ext = name.rpartition(".")
        if dot and len(ext) <= 10 and base:
            name = base[:-1] + "." + ext
        else:
            name = name[:-1]
    return name


def filename_from_headers(headers, url: str, content_type: str | None = None) -> str:
    name = None
    cd = headers.get("Content-Disposition")
    if cd:
        msg = Message()
        msg["content-disposition"] = cd
        name = msg.get_filename()
    if not name:
        path = urlparse(url).path
        name = unquote(os.path.basename(path.rstrip("/")))
    name = sanitize_filename(name or "")
    if "." not in name and content_type:
        ext = mimetypes.guess_extension(content_type.split(";")[0].strip())
        if ext:
            name += ext
    return name


def unique_path(directory: str, filename: str) -> str:
    """Return a path in `directory` that doesn't clash with an existing file."""
    path = os.path.join(directory, filename)
    if not os.path.exists(path) and not os.path.exists(path + ".rgpart"):
        return path
    base, ext = os.path.splitext(filename)
    i = 1
    while True:
        path = os.path.join(directory, f"{base} ({i}){ext}")
        if not os.path.exists(path) and not os.path.exists(path + ".rgpart"):
            return path
        i += 1
