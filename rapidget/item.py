"""The download item data model."""

import os
import threading
import time
import uuid

ACTIVE_STATES = ("probing", "downloading", "merging")
PERSISTED = (
    "id", "kind", "url", "page_url", "filename", "directory", "total", "downloaded",
    "status", "error", "created", "finished", "resumable", "segments", "headers",
    "from_browser", "video_format", "merge_ext", "audio_mp3", "title", "suggested_name",
    "category", "info_hash", "torrent_files", "file_priorities", "uploaded", "seeding",
    "in_queue", "checksum", "checksum_state", "checksum_actual",
)


class DownloadItem:
    def __init__(self, url, kind="http", **kw):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind                 # "http" | "video" | "torrent"
        self.url = url
        self.page_url = None
        self.filename = None             # decided once the download starts
        self.directory = None
        self.suggested_name = None
        self.category = None
        self.total = None
        self.downloaded = 0
        self.status = "queued"           # queued|probing|downloading|merging|paused|completed|failed
        self.error = None
        self.created = time.time()
        self.finished = None
        self.resumable = False
        self.segments = []               # [[start, end, done], ...]
        self.headers = {}
        self.from_browser = False
        self.in_queue = False            # part of the queue that "Start Queue" and the scheduler run
        self.checksum = None             # expected hex digest; the algorithm follows from its length
        self.checksum_state = None       # None | "verifying" | "ok" | "mismatch"
        self.checksum_actual = None
        # video-only
        self.video_format = None
        self.merge_ext = None
        self.audio_mp3 = False
        self.title = None
        # torrent-only
        self.info_hash = None
        self.torrent_files = []          # [[path inside the torrent, size], ...]
        self.file_priorities = []        # libtorrent priority per file, 0 = skip
        self.uploaded = 0
        self.seeding = False
        # runtime-only
        self.speed = 0.0
        self.eta = None
        self.upload_speed = 0.0
        self.peers = 0
        self.seeds = 0
        self.detail = None
        self.verify_progress = 0.0
        self.seg_lock = threading.Lock()
        for k, v in kw.items():
            setattr(self, k, v)

    @property
    def display_name(self):
        return self.filename or self.title or self.suggested_name or self.url

    @property
    def path(self):
        if self.filename and self.directory:
            return os.path.join(self.directory, self.filename)
        return None

    @property
    def part_path(self):
        p = self.path
        return p + ".rgpart" if p else None

    @property
    def is_active(self):
        return self.status in ACTIVE_STATES

    @property
    def fraction(self):
        if self.total:
            return min(1.0, self.downloaded / self.total)
        return None

    def to_dict(self):
        with self.seg_lock:
            d = {k: getattr(self, k) for k in PERSISTED}
            d["segments"] = [list(s) for s in self.segments]
        return d

    @classmethod
    def from_dict(cls, d):
        it = cls(d.get("url", ""))
        for k in PERSISTED:
            if k in d:
                setattr(it, k, d[k])
        return it
