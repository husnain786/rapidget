"""Download queue: owns items, starts workers, persists state."""

import json
import os
import threading
import time

from .config import DATA_DIR, STATE_FILE
from .engine import HttpWorker
from .item import DownloadItem
from .utils import category_for


class DownloadManager:
    def __init__(self, settings):
        self.settings = settings
        self.items: list[DownloadItem] = []
        self.workers = {}
        self._lock = threading.RLock()
        self._last_sample = {}
        self._dirty = True
        self.listeners = []          # callables(event, item) - called from worker threads!
        self._torrents = None
        self._cleanups = []
        self.queue_running = False
        self._load()
        if settings["auto_update_ytdlp"]:
            from .ytdlp_update import start_background
            start_background()
        self._resume_seeding()
        for it in self.items:
            if it.kind == "http" and it.status == "completed" and it.checksum and it.checksum_state is None:
                self.verify(it)
    def _load(self):
        try:
            with open(STATE_FILE) as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        for d in data.get("items", []):
            it = DownloadItem.from_dict(d)
            if it.status in ("probing", "downloading", "merging", "queued"):
                it.status = "paused"
            if it.checksum_state == "verifying":
                it.checksum_state = None
            self.items.append(it)

    def save(self, force=False):
        if not (self._dirty or force or any(i.is_active for i in self.items)):
            return
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with self._lock:
            data = {"items": [it.to_dict() for it in self.items]}
        tmp = STATE_FILE.with_suffix(".tmp")
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, STATE_FILE)
        self._dirty = False
    def _emit(self, event, item):
        self._dirty = True
        for cb in list(self.listeners):
            try:
                cb(event, item)
            except Exception:
                pass
    def add_http(self, url, headers=None, suggested_name=None, from_browser=False,
                 directory=None, filename=None, start=True, checksum=None):
        it = DownloadItem(url, kind="http", headers=headers or {},
                          suggested_name=suggested_name, from_browser=from_browser)
        if directory and filename:
            it.directory, it.filename = directory, filename
            it.category = category_for(filename)
        it.checksum = checksum
        if not start:
            it.status, it.in_queue = "paused", True
        with self._lock:
            self.items.insert(0, it)
        self._emit("added", it)
        self.schedule()
        return it

    def add_video(self, url, choice, title, directory, filename, category, headers=None, start=True):
        it = DownloadItem(url, kind="video", page_url=url, headers=headers or {},
                          video_format=choice["format"], merge_ext=choice.get("merge_ext"),
                          audio_mp3=choice.get("audio_mp3", False), title=title,
                          directory=directory, filename=filename, category=category,
                          total=choice.get("size"))
        if not start:
            it.status, it.in_queue = "paused", True
        with self._lock:
            self.items.insert(0, it)
        self._emit("added", it)
        self.schedule()
        return it
    @property
    def torrents(self):
        """The shared libtorrent session, created on first use."""
        with self._lock:
            if self._torrents is None:
                from .torrent import TorrentSession
                self._torrents = TorrentSession(self.settings, self._emit)
            return self._torrents

    def _resume_seeding(self):
        from . import torrent
        seeds = [it for it in self.items if it.kind == "torrent" and it.seeding]
        if not seeds:
            return
        if not torrent.available() or self.settings["seed_mode"] == "stop":
            for it in seeds:
                it.seeding = False
            return
        for it in seeds:
            self.torrents.start_seeding(it)

    def find_torrent(self, info_hash):
        return next((it for it in self.items if it.kind == "torrent" and it.info_hash == info_hash), None)

    def add_torrent(self, source, meta, directory, priorities, start=True):
        from .torrent import save_torrent_data
        save_torrent_data(meta)
        selected = [f for f, p in zip(meta.files, priorities) if p]
        it = DownloadItem(source, kind="torrent", info_hash=meta.info_hash, filename=meta.name,
                          directory=directory, category="Torrents", torrent_files=meta.files,
                          file_priorities=list(priorities), total=sum(size for _, size in selected))
        if not start:
            it.status, it.in_queue = "paused", True
        with self._lock:
            self.items.insert(0, it)
        self._emit("added", it)
        self.schedule()
        return it

    def apply_torrent_limits(self):
        if self._torrents:
            self._torrents.apply_limits()

    def stop_seeding(self, item):
        if item.seeding and self._torrents:
            self._torrents.stop_seeding(item)

    def _make_worker(self, it):
        if it.kind == "video":
            from .video import VideoWorker
            return VideoWorker(it, self.settings, self._worker_done)
        if it.kind == "torrent":
            from .torrent import INSTALL_HINT, TorrentWorker, available
            if not available():
                it.status, it.error = "failed", INSTALL_HINT
                self._emit("changed", it)
                return None
            return TorrentWorker(it, self.torrents, self._worker_done)
        return HttpWorker(it, self.settings, self._worker_done)

    def _worker_done(self, item):
        with self._lock:
            self.workers.pop(item.id, None)
            if item not in self.items:
                return  # removed while running; remove() cleans up its files
        if item.status == "completed" and item.checksum and item.kind == "http":
            self.verify(item)
        self._emit("finished" if item.status == "completed" else "changed", item)
        self.save(force=True)
        self.schedule()
        self._check_queue_done()

    def queue_pending(self):
        return [it for it in self.items if it.in_queue and it.status not in ("completed", "failed")]

    def set_in_queue(self, item, on):
        item.in_queue = on
        self._emit("changed", item)

    def start_queue(self):
        """Start every paused or failed item in the queue. Returns how many were started."""
        started = 0
        for it in self.items:
            if it.in_queue and it.status in ("paused", "failed"):
                it.status, it.error = "queued", None
                started += 1
        self.queue_running = bool(self.queue_pending())
        self._emit("queue", None)
        self.schedule()
        return started

    def stop_queue(self):
        self.queue_running = False
        for it in list(self.items):
            if it.in_queue and (it.is_active or it.status == "queued"):
                self.pause(it)
        self._emit("queue", None)

    def _check_queue_done(self):
        verifying = any(it.checksum_state == "verifying" for it in self.items)
        if self.queue_running and not self.queue_pending() and not verifying:
            self.queue_running = False
            self._emit("queue_done", None)

    def verify(self, item):
        from .checksum import verify_file
        item.checksum_state, item.verify_progress = "verifying", 0.0
        self._emit("changed", item)

        def work():
            def progress(frac):
                item.verify_progress = frac
            try:
                item.checksum_actual = verify_file(item.path, item.checksum, progress)
                item.checksum_state = "ok" if item.checksum_actual == item.checksum.lower() else "mismatch"
            except (OSError, ValueError) as e:
                item.checksum_state, item.checksum_actual = "mismatch", None
                item.error = f"Couldn't check the file: {e}"
            self._emit("verified", item)
            self.save(force=True)
            self._check_queue_done()
        threading.Thread(target=work, daemon=True, name=f"verify-{item.id}").start()

    def schedule(self):
        with self._lock:
            running = len(self.workers)
            limit = max(1, int(self.settings["max_active"]))
            for it in reversed(self.items):          # oldest first
                if running >= limit:
                    break
                if it.status == "queued" and it.id not in self.workers:
                    w = self._make_worker(it)
                    if w is None:
                        continue
                    it.status = "probing" if it.kind == "http" else "downloading"
                    self.workers[it.id] = w
                    w.start()
                    running += 1
                    self._emit("changed", it)

    def pause(self, item):
        with self._lock:
            w = self.workers.get(item.id)
            if w:
                w.stop()
            elif item.status == "queued":
                item.status = "paused"
        self._emit("changed", item)

    def resume(self, item):
        if item.status in ("paused", "failed"):
            item.status = "queued"
            item.error = None
            self._emit("changed", item)
            self.schedule()

    def pause_all(self):
        for it in list(self.items):
            if it.is_active or it.status == "queued":
                self.pause(it)

    def resume_all(self):
        for it in list(self.items):
            if it.status in ("paused", "failed"):
                it.status = "queued"
                it.error = None
        self._dirty = True
        self.schedule()

    def remove(self, item, delete_file=False):
        with self._lock:
            w = self.workers.pop(item.id, None)
            if item in self.items:
                self.items.remove(item)
        was_done = item.status == "completed"
        if item.kind == "torrent":
            self.stop_seeding(item)
        self._emit("removed", item)
        self.save(force=True)
        self._check_queue_done()

        def cleanup():
            if w:
                # A stalled connection can take a while to notice the stop, and the worker
                # may still write or rename files until it exits.
                w.stop()
                w.join()
            if item.kind == "torrent":
                from .torrent import delete_torrent_files
                delete_torrent_files(item, include_data=not was_done or delete_file)
            elif not was_done or delete_file:
                finished_late = item.status == "completed"
                self._delete_files(item, include_final=delete_file or finished_late)

        if w:
            t = threading.Thread(target=cleanup, daemon=True, name=f"remove-{item.id}")
            self._cleanups = [c for c in self._cleanups if c.is_alive()] + [t]
            t.start()
        else:
            cleanup()

    def _delete_files(self, item, include_final):
        paths = []
        if item.path:
            paths.append(item.path + ".rgpart")
            if item.kind == "video" and item.directory and item.filename:
                stem = os.path.splitext(item.filename)[0]
                try:
                    for name in os.listdir(item.directory):
                        if name.startswith(stem + ".") and (name.endswith(".part") or ".part-Frag" in name
                                                           or name.endswith(".ytdl")):
                            paths.append(os.path.join(item.directory, name))
                except OSError:
                    pass
            if include_final:
                paths.append(item.path)
        for p in paths:
            try:
                os.remove(p)
            except OSError:
                pass

    def clear_completed(self):
        with self._lock:
            done = [i for i in self.items if i.status == "completed"]
            for it in done:
                self.items.remove(it)
        for it in done:
            if it.kind == "torrent":
                self.stop_seeding(it)
                from .torrent import delete_torrent_files
                delete_torrent_files(it, include_data=False)
            self._emit("removed", it)
        self.save(force=True)

    def shutdown(self):
        with self._lock:
            workers = list(self.workers.values())
        for w in workers:
            w.stop()
        for w in workers:
            w.join(timeout=5)
        for t in self._cleanups:
            t.join(timeout=5)
        if self._torrents:
            self._torrents.shutdown()
        self.save(force=True)
    def tick(self):
        """Call ~every 0.5 s from the UI thread to update speed / ETA."""
        now = time.monotonic()
        for it in list(self.items):
            if it.kind == "torrent":
                continue
            if it.status not in ("downloading", "merging"):
                self._last_sample.pop(it.id, None)
                continue
            prev = self._last_sample.get(it.id)
            self._last_sample[it.id] = (now, it.downloaded)
            if not prev:
                continue
            dt = now - prev[0]
            if dt <= 0:
                continue
            inst = max(0.0, (it.downloaded - prev[1]) / dt)
            it.speed = inst if it.speed == 0 else it.speed * 0.7 + inst * 0.3
            if it.total and it.speed > 1:
                it.eta = (it.total - it.downloaded) / it.speed
            else:
                it.eta = None

    @property
    def active_count(self):
        return len(self.workers)
