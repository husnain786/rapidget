"""Multi-connection HTTP download engine.

A file is split into segments that are fetched in parallel with HTTP Range
requests. When a connection finishes its segment it steals half of the
largest remaining segment ("dynamic segmentation"), so all connections stay
busy until the end. Progress is stored per segment, so downloads can be
paused and resumed - even after the app restarts.
"""

import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request

from .utils import category_for, filename_from_headers, unique_path

CHUNK = 64 * 1024
MIN_SPLIT = 1024 * 1024        # never split below ~1 MB per piece
MAX_RETRIES = 6
DEFAULT_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36")


class StopRequested(Exception):
    pass


class DownloadError(Exception):
    pass


def open_url(url, headers=None, byte_range=None, timeout=30):
    h = {"User-Agent": DEFAULT_UA, "Accept": "*/*", "Accept-Encoding": "identity"}
    for k, v in (headers or {}).items():
        if v:
            h[k.title()] = v
    if byte_range:
        h["Range"] = byte_range
    req = urllib.request.Request(url, headers=h)
    return urllib.request.urlopen(req, timeout=timeout)


def friendly_error(e) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"Server returned {e.code} {e.reason}"
    if isinstance(e, urllib.error.URLError):
        return f"Network error: {e.reason}"
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "Connection timed out"
    return str(e) or e.__class__.__name__


def probe(url, headers=None):
    """Open the URL and find out size, resume support, name and type."""
    resp = open_url(url, headers, "bytes=0-")
    ctype = resp.headers.get("Content-Type", "") or ""
    total, resumable = None, False
    if resp.status == 206:
        m = re.search(r"/(\d+)\s*$", resp.headers.get("Content-Range", ""))
        if m:
            total, resumable = int(m.group(1)), True
    if total is None:
        cl = resp.headers.get("Content-Length", "")
        if cl.isdigit():
            total = int(cl)
    name = filename_from_headers(resp.headers, resp.geturl(), ctype)
    return resp, total, resumable, name, ctype


class HttpWorker(threading.Thread):
    def __init__(self, item, settings, on_done):
        super().__init__(daemon=True, name=f"http-{item.id}")
        self.item = item
        self.settings = settings
        self.on_done = on_done
        self._stop_evt = threading.Event()
        self._resp = None
        self._active = set()
        self._last_error = None

    def stop(self):
        self._stop_evt.set()

    @property
    def stopping(self):
        return self._stop_evt.is_set()
    def run(self):
        it = self.item
        try:
            if not it.resumable or not it.segments:
                self._prepare()
            if self.stopping:
                raise StopRequested
            it.status = "downloading"
            if it.resumable:
                self._download_segmented()
            else:
                self._download_single()
            self._finish()
        except StopRequested:
            it.status = "paused"
        except Exception as e:  # noqa: BLE001 - report anything to the user
            it.status = "failed"
            it.error = friendly_error(e)
        finally:
            if self._resp is not None:
                try:
                    self._resp.close()
                except Exception:
                    pass
            it.speed, it.eta = 0.0, None
            self.on_done(it)
    def _prepare(self):
        it = self.item
        it.status = "probing"
        it.error = None
        resp, total, resumable, name, ctype = probe(it.url, it.headers)
        if ctype.startswith("text/html") and not it.from_browser:
            resp.close()
            raise DownloadError("This link opens a web page, not a file.")

        if not it.filename:
            name = it.suggested_name or name
            base = self.settings["download_dir"]
            it.category = category_for(name)
            directory = os.path.join(base, it.category) if self.settings["categorize"] else base
            os.makedirs(directory, exist_ok=True)
            path = unique_path(directory, name)
            it.directory, it.filename = os.path.dirname(path), os.path.basename(path)
        else:
            os.makedirs(it.directory, exist_ok=True)

        it.total = total
        it.resumable = bool(resumable and total)
        it.downloaded = 0
        if it.resumable:
            resp.close()
            pieces = max(1, min(int(self.settings["connections"]), total // MIN_SPLIT))
            size = total // pieces
            with it.seg_lock:
                it.segments = [
                    [i * size, (i + 1) * size - 1 if i < pieces - 1 else total - 1, 0]
                    for i in range(pieces)
                ]
            with open(it.part_path, "wb") as f:
                f.truncate(total)
        else:
            self._resp = resp
    def _download_segmented(self):
        it = self.item
        if not os.path.exists(it.part_path):
            # partial file vanished: start the segments over
            with it.seg_lock:
                for s in it.segments:
                    s[2] = 0
        fd = os.open(it.part_path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            if os.fstat(fd).st_size != it.total:
                os.ftruncate(fd, it.total)
            with it.seg_lock:
                it.downloaded = sum(s[2] for s in it.segments)
            n = max(1, int(self.settings["connections"]))
            threads = [threading.Thread(target=self._seg_worker, args=(fd,), daemon=True)
                       for _ in range(n)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        finally:
            os.close(fd)
        if self.stopping:
            raise StopRequested
        with it.seg_lock:
            complete = all(s[0] + s[2] > s[1] for s in it.segments)
        if not complete:
            raise DownloadError(friendly_error(self._last_error) if self._last_error
                                else "Some parts could not be downloaded")

    def _claim(self):
        segs = self.item.segments
        with self.item.seg_lock:
            for i, s in enumerate(segs):
                if i not in self._active and s[0] + s[2] <= s[1]:
                    self._active.add(i)
                    return i
            # nothing free: split the biggest piece another connection is working on
            best, best_rem = None, 0
            for i in self._active:
                s = segs[i]
                rem = s[1] - (s[0] + s[2]) + 1
                if rem > best_rem:
                    best, best_rem = i, rem
            if best is None or best_rem < 2 * MIN_SPLIT:
                return None
            s = segs[best]
            mid = s[0] + s[2] + best_rem // 2
            segs.append([mid, s[1], 0])
            s[1] = mid - 1
            idx = len(segs) - 1
            self._active.add(idx)
            return idx

    def _seg_worker(self, fd):
        while not self.stopping:
            idx = self._claim()
            if idx is None:
                return
            try:
                self._fetch(fd, idx)
            except StopRequested:
                return
            except Exception as e:  # noqa: BLE001
                self._last_error = e
                return  # this connection gives up; others pick up its piece
            finally:
                with self.item.seg_lock:
                    self._active.discard(idx)

    def _fetch(self, fd, idx):
        it = self.item
        lock = it.seg_lock
        s = it.segments[idx]
        attempts = 0
        while True:
            with lock:
                start, end = s[0] + s[2], s[1]
            if start > end:
                return
            try:
                with open_url(it.url, it.headers, f"bytes={start}-{end}") as resp:
                    if resp.status != 206:
                        raise DownloadError("Server stopped accepting resume requests")
                    while True:
                        if self.stopping:
                            raise StopRequested
                        data = resp.read(CHUNK)
                        if not data:
                            break
                        with lock:
                            pos = s[0] + s[2]
                            allowed = s[1] - pos + 1
                        if allowed <= 0:
                            return  # another connection took over the rest
                        if len(data) > allowed:
                            data = data[:allowed]
                        os.pwrite(fd, data, pos)
                        with lock:
                            s[2] += len(data)
                            it.downloaded += len(data)
                        attempts = 0
                with lock:
                    if s[0] + s[2] > s[1]:
                        return
                raise ConnectionError("Connection closed early")
            except (StopRequested, DownloadError):
                raise
            except Exception as e:  # noqa: BLE001
                attempts += 1
                if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404, 410):
                    attempts += 2  # probably permanent, give up sooner
                if attempts > MAX_RETRIES:
                    raise
                self._stop_evt.wait(min(2 ** attempts, 20))
                if self.stopping:
                    raise StopRequested
    def _download_single(self):
        it = self.item
        resp = self._resp or open_url(it.url, it.headers)
        self._resp = resp
        it.downloaded = 0
        with open(it.part_path, "wb") as f:
            while True:
                if self.stopping:
                    raise StopRequested
                data = resp.read(CHUNK)
                if not data:
                    break
                f.write(data)
                it.downloaded += len(data)
        if it.total and it.downloaded < it.total:
            raise DownloadError("Connection closed before the download finished")
        it.total = it.downloaded
    def _finish(self):
        it = self.item
        part, final = it.part_path, it.path
        if os.path.exists(final):
            final = unique_path(it.directory, it.filename)
            it.filename = os.path.basename(final)
        os.replace(part, final)
        it.downloaded = it.total or it.downloaded
        with it.seg_lock:
            it.segments = []
        it.status = "completed"
        it.finished = time.time()
