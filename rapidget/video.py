"""Video support (YouTube and 1000+ sites) built on yt-dlp."""

import os
import sys
import threading
import time

from .ytdlp_update import VENDOR, active_dir

# A newer yt-dlp downloaded at runtime goes in front of the bundled one
for _path in (VENDOR, active_dir()):
    if _path and _path.is_dir() and str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import yt_dlp  # noqa: E402
from yt_dlp.utils import DownloadCancelled  # noqa: E402

from .config import ffmpeg_path, js_runtimes  # noqa: E402
from .utils import human_size, sanitize_filename, unique_path  # noqa: E402

_extractors = None
_ext_lock = threading.Lock()


class _Logger:
    def __init__(self):
        self.errors = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        self.errors.append(msg)


def clean_error(e) -> str:
    msg = str(e)
    for prefix in ("ERROR: ", "\x1b[0;31mERROR:\x1b[0m "):
        if msg.startswith(prefix):
            msg = msg[len(prefix):]
    return msg.strip()


def base_opts():
    o = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "logger": _Logger(),
        "retries": 10,
        "fragment_retries": 10,
    }
    rt = js_runtimes()
    if rt:
        o["js_runtimes"] = rt
    ff = ffmpeg_path()
    if ff:
        o["ffmpeg_location"] = ff
    return o


def is_video_site(url: str) -> bool:
    """True if a dedicated yt-dlp extractor (not the generic one) handles the URL."""
    global _extractors
    with _ext_lock:
        if _extractors is None:
            _extractors = [ie for ie in yt_dlp.extractor.gen_extractor_classes()
                           if ie.ie_key() != "Generic"]
    return any(ie.suitable(url) for ie in _extractors)


def extract_info(url: str, headers=None) -> dict:
    opts = base_opts()
    opts["skip_download"] = True
    if headers:
        hh = {k: v for k, v in headers.items() if k.lower() in ("referer", "user-agent") and v}
        if hh:
            opts["http_headers"] = hh
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if info and info.get("_type") == "playlist":
            entries = [e for e in (info.get("entries") or []) if e]
            if not entries:
                raise ValueError("No videos found on this page.")
            info = entries[0]
        return ydl.sanitize_info(info)


def extract_playlist(url: str) -> dict:
    """List a playlist's videos without opening each one."""
    opts = base_opts()
    opts.update({"skip_download": True, "noplaylist": False, "extract_flat": "in_playlist"})
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info or info.get("_type") not in ("playlist", "multi_video"):
        raise ValueError("This link is not a playlist. Use Add URL to download a single video.")
    videos = []
    for e in info.get("entries") or []:
        if not e:
            continue
        link = e.get("webpage_url") or e.get("url") or ""
        if not link.startswith(("http://", "https://")):
            continue
        videos.append({"url": link, "title": e.get("title") or link, "duration": e.get("duration")})
    if not videos:
        raise ValueError("No videos were found in this playlist.")
    return {"title": info.get("title") or "Playlist", "uploader": info.get("uploader") or info.get("channel"),
            "videos": videos}


PLAYLIST_QUALITIES = [
    # (label, format, merge_ext, ext, audio_mp3, needs_ffmpeg)
    ("Best up to 1080p", "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
     "mp4", "mp4", False, True),
    ("Best up to 720p", "bv*[height<=720][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=720]+ba/b[height<=720]/b",
     "mp4", "mp4", False, True),
    ("Best up to 480p", "bv*[height<=480][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=480]+ba/b[height<=480]/b",
     "mp4", "mp4", False, True),
    ("Best single file (no ffmpeg needed)", "b[height<=1080]/b", None, "mp4", False, False),
    ("Audio only · MP3", "ba/b", None, "mp3", True, True),
    ("Audio only · M4A", "ba[ext=m4a]/ba/b", None, "m4a", False, False),
]


def playlist_choice(index):
    label, fmt, merge_ext, ext, mp3, _ = PLAYLIST_QUALITIES[index]
    return dict(kind="audio" if ext in ("mp3", "m4a") else "video", label=label, format=fmt,
                merge_ext=merge_ext, ext=ext, size=None, audio_mp3=mp3)


def pick_thumbnail(info):
    thumbs = [t for t in (info.get("thumbnails") or []) if t.get("url")]
    jpgs = [t for t in thumbs if ".jpg" in t["url"] and (t.get("width") or 0) <= 720]
    if jpgs:
        return max(jpgs, key=lambda t: (t.get("width") or 0, t.get("preference") or 0))["url"]
    return info.get("thumbnail")
def _size(f, duration):
    s = f.get("filesize") or f.get("filesize_approx")
    if not s and f.get("tbr") and duration:
        s = int(f["tbr"] * 1000 / 8 * duration)
    return s


def _codec_name(vcodec):
    v = (vcodec or "").lower()
    if v.startswith(("avc", "h264")):
        return "H.264"
    if v.startswith(("hev", "hvc", "h265")):
        return "H.265"
    if v.startswith("vp9") or v.startswith("vp09"):
        return "VP9"
    if v.startswith("av01"):
        return "AV1"
    return ""


def _has(codec):
    return codec not in (None, "none")


def build_choices(info: dict, has_ffmpeg: bool):
    """Turn yt-dlp formats into a short, human list of choices."""
    duration = info.get("duration")
    formats = [f for f in (info.get("formats") or [info])
               if f.get("ext") != "mhtml" and "storyboard" not in (f.get("format_note") or "")]

    audio = [f for f in formats if not _has(f.get("vcodec")) and _has(f.get("acodec"))
             and "drc" not in str(f.get("format_id"))
             and not str(f.get("acodec")).startswith(("ac-3", "ec-3"))]
    video_only = [f for f in formats if _has(f.get("vcodec")) and not _has(f.get("acodec"))
                  and f.get("height")]
    muxed = [f for f in formats if f not in audio and f not in video_only
             and (f.get("height") or _has(f.get("vcodec")) or f.get("url"))]

    def abr(f):
        return f.get("abr") or f.get("tbr") or 0

    best_audio = max(audio, key=abr) if audio else None
    m4a = [f for f in audio if f.get("ext") == "m4a"]
    best_m4a = max(m4a, key=abr) if m4a else None

    def vkey(f):
        direct = (f.get("protocol") or "https").startswith("http")  # not HLS/DASH manifests
        return (direct, f.get("ext") == "mp4", f.get("fps") or 0, f.get("tbr") or 0)

    choices = []
    heights = sorted({f["height"] for f in video_only + muxed if f.get("height")}, reverse=True)
    for h in heights:
        vo = [f for f in video_only if f.get("height") == h]
        mx = [f for f in muxed if f.get("height") == h]
        if vo and best_audio and has_ffmpeg:
            v = max(vo, key=vkey)
            a = best_m4a if (v.get("ext") == "mp4" and best_m4a) else best_audio
            if v.get("ext") == "mp4" and a.get("ext") in ("m4a", "mp4"):
                ext = "mp4"
            elif v.get("ext") == "webm" and a.get("ext") == "webm":
                ext = "webm"
            else:
                ext = "mkv"
            fmt = f"{v['format_id']}+{a['format_id']}/bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
            vs, as_ = _size(v, duration), _size(a, duration)
            size = (vs or 0) + (as_ or 0) or None
            fps = v.get("fps") or 0
            codec = _codec_name(v.get("vcodec"))
        elif mx:
            v = max(mx, key=vkey)
            ext = v.get("ext") or "mp4"
            fmt = f"{v['format_id']}/best[height<={h}]/best"
            size = _size(v, duration)
            fps = v.get("fps") or 0
            codec = _codec_name(v.get("vcodec"))
        else:
            continue
        label = f"{h}p" + (f"{int(fps)}" if fps and fps > 30 else "")
        if h >= 2160:
            label += " (4K)"
        elif h >= 1440:
            label += " (2K)"
        elif h >= 720:
            label += " (HD)"
        detail = " · ".join(x for x in (ext.upper(), codec, f"~{human_size(size)}" if size else "size unknown") if x)
        choices.append(dict(kind="video", label=label, detail=detail, format=fmt,
                            merge_ext=ext if "+" in fmt.split("/")[0] else None,
                            ext=ext, size=size, audio_mp3=False))

    if best_audio:
        if has_ffmpeg:
            s = _size(best_audio, duration)
            choices.append(dict(kind="audio", label="Audio only · MP3",
                                detail=f"MP3 192 kbps · ~{human_size(s)}" if s else "MP3 192 kbps",
                                format="bestaudio/best", merge_ext=None, ext="mp3",
                                size=s, audio_mp3=True))
        a = best_m4a or best_audio
        s = _size(a, duration)
        choices.append(dict(kind="audio", label=f"Audio only · {a.get('ext', '').upper()}",
                            detail=f"Original quality · {int(abr(a))} kbps"
                                   + (f" · ~{human_size(s)}" if s else ""),
                            format=f"{a['format_id']}/bestaudio/best", merge_ext=None,
                            ext=a.get("ext") or "m4a", size=s, audio_mp3=False))

    if not choices:
        choices.append(dict(kind="video", label="Best available", detail=(info.get("ext") or "").upper(),
                            format="best", merge_ext=None, ext=info.get("ext") or "mp4",
                            size=_size(info, duration), audio_mp3=False))
    return choices
class VideoWorker(threading.Thread):
    def __init__(self, item, settings, on_done):
        super().__init__(daemon=True, name=f"video-{item.id}")
        self.item = item
        self.settings = settings
        self.on_done = on_done
        self._stop_evt = threading.Event()
        self._base = 0
        self._est = None

    def stop(self):
        self._stop_evt.set()

    @property
    def stopping(self):
        return self._stop_evt.is_set()

    def _hook(self, d):
        if self.stopping:
            raise DownloadCancelled()
        it = self.item
        st = d.get("status")
        cur = d.get("downloaded_bytes") or 0
        tot = d.get("total_bytes") or d.get("total_bytes_estimate")
        if st == "downloading":
            it.status = "downloading"
            it.downloaded = self._base + cur
            if tot:
                it.total = max(self._est or 0, int(self._base + tot))
        elif st == "finished":
            self._base += tot or cur

    def _pp_hook(self, d):
        if self.stopping:
            raise DownloadCancelled()
        if d.get("status") == "started":
            self.item.status = "merging"

    def run(self):
        it = self.item
        try:
            it.status = "downloading"
            it.error = None
            self._est = it.total
            os.makedirs(it.directory, exist_ok=True)
            stem = os.path.splitext(it.filename)[0]
            opts = base_opts()
            opts.update({
                "format": it.video_format or "best",
                "outtmpl": {"default": os.path.join(it.directory, stem + ".%(ext)s")},
                "progress_hooks": [self._hook],
                "postprocessor_hooks": [self._pp_hook],
                "concurrent_fragment_downloads": max(1, int(self.settings["connections"])),
                "continuedl": True,
                "overwrites": False,
            })
            if it.merge_ext:
                opts["merge_output_format"] = it.merge_ext
            if it.audio_mp3:
                opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                           "preferredcodec": "mp3", "preferredquality": "192"}]
            hh = {k: v for k, v in (it.headers or {}).items()
                  if k.lower() in ("referer", "user-agent") and v}
            if hh:
                opts["http_headers"] = hh
            info = None
            for attempt in range(4):
                try:
                    self._base = 0
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(it.page_url or it.url, download=True)
                    break
                except DownloadCancelled:
                    raise
                except Exception as e:  # noqa: BLE001
                    # YouTube sometimes rejects a stream URL (HTTP 403). A fresh
                    # extraction gets new URLs and the .part file is resumed.
                    if self.stopping or attempt == 3 or "403" not in str(e):
                        raise
                    self._stop_evt.wait(1 + attempt)
            if info and info.get("_type") == "playlist":
                info = next((e for e in info.get("entries") or [] if e), info)
            final = None
            for rd in (info or {}).get("requested_downloads") or []:
                final = rd.get("filepath") or final
            if final and os.path.exists(final):
                it.directory, it.filename = os.path.dirname(final), os.path.basename(final)
                it.total = it.downloaded = os.path.getsize(final)
            else:
                it.downloaded = it.total or it.downloaded
            it.status = "completed"
            it.finished = time.time()
        except DownloadCancelled:
            it.status = "paused"
        except Exception as e:  # noqa: BLE001
            if self.stopping:
                it.status = "paused"
            else:
                it.status = "failed"
                it.error = clean_error(e)
        finally:
            it.speed, it.eta = 0.0, None
            self.on_done(it)


def plan_video_path(settings, title: str, ext: str, audio: bool):
    base = settings["download_dir"]
    cat = "Music" if audio else "Videos"
    directory = os.path.join(base, cat) if settings["categorize"] else base
    os.makedirs(directory, exist_ok=True)
    name = sanitize_filename(title or "video", "video") + "." + ext
    path = unique_path(directory, name)
    return os.path.dirname(path), os.path.basename(path), cat
