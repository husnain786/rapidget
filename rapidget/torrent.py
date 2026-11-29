"""BitTorrent downloads through libtorrent (rasterbar).

One libtorrent session is shared by every torrent. A TorrentWorker thread
follows a torrent while it downloads, like the HTTP and video workers. Once
the download is finished the worker exits, and if the seeding setting asks
for it, the session keeps the torrent and seeds it in its own loop, so
seeding doesn't count against the active download limit.
"""

import os
import sys
import threading
import time
import urllib.parse

from . import VERSION
from .config import DATA_DIR

try:
    import libtorrent as lt
except ImportError:
    lt = None

TORRENT_DIR = DATA_DIR / "torrents"
if sys.platform == "win32":
    INSTALL_HINT = "Torrent support could not be loaded (libtorrent is missing)."
else:
    INSTALL_HINT = "Torrent support needs libtorrent. Install it with: sudo apt install python3-libtorrent"
CHECKING = ("checking_files", "checking_resume_data", "queued_for_checking", "allocating")


def available():
    return lt is not None


def is_magnet(text):
    return text.lower().startswith("magnet:?")


def looks_like_torrent_url(url):
    return urllib.parse.urlsplit(url).path.lower().endswith(".torrent")


class TorrentError(Exception):
    pass


class TorrentMeta:
    """What the popup shows and the manager stores for a new torrent."""

    def __init__(self, info_hash, name, files, pads, torrent_data, trackers=()):
        self.info_hash = info_hash
        self.name = name
        self.files = files                  # [[path inside the torrent, size], ...], one per libtorrent file
        self.pads = pads                    # indexes of padding files, never shown or downloaded
        self.torrent_data = torrent_data    # bencoded .torrent
        self.trackers = list(trackers)

    @property
    def total(self):
        return sum(size for i, (_, size) in enumerate(self.files) if i not in self.pads)


def _hash_of(obj):
    return str(obj.info_hashes().get_best())


def _meta_from_info(ti, trackers=()):
    fs = ti.files()
    files = [[fs.file_path(i), fs.file_size(i)] for i in range(fs.num_files())]
    pads = {i for i in range(fs.num_files()) if fs.file_flags(i) & lt.file_storage.flag_pad_file}
    data = lt.bencode(lt.create_torrent(ti).generate())
    return TorrentMeta(_hash_of(ti), ti.name(), files, pads, data, trackers)


def magnet_hash(magnet):
    if lt is None:
        return None
    try:
        return str(lt.parse_magnet_uri(magnet).info_hashes.get_best())
    except RuntimeError:
        return None


def meta_from_bytes(data):
    if lt is None:
        raise TorrentError(INSTALL_HINT)
    try:
        ti = lt.torrent_info(lt.bdecode(data))
    except (RuntimeError, TypeError) as e:
        raise TorrentError("This is not a valid .torrent file") from e
    return _meta_from_info(ti)


def resume_path(info_hash):
    return TORRENT_DIR / f"{info_hash}.resume"


def torrent_path(info_hash):
    return TORRENT_DIR / f"{info_hash}.torrent"


def parts_path(item):
    return os.path.join(item.directory, f".{item.info_hash}.parts")


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


def delete_torrent_files(item, include_data):
    for p in (resume_path(item.info_hash), torrent_path(item.info_hash)):
        _remove_quietly(p)
    if not item.directory:
        return
    _remove_quietly(parts_path(item))
    if not include_data:
        return
    dirs = set()
    for path, _ in item.torrent_files or []:
        full = os.path.join(item.directory, path)
        _remove_quietly(full)
        d = os.path.dirname(full)
        while d.startswith(item.directory + os.sep):
            dirs.add(d)
            d = os.path.dirname(d)
    for d in sorted(dirs, key=len, reverse=True):
        try:
            os.rmdir(d)
        except OSError:
            pass


class TorrentSession:
    def __init__(self, settings, on_change):
        self.settings = settings
        self.on_change = on_change
        self.seeding = {}               # info_hash -> (item, handle)
        self._resume_waits = {}         # info_hash -> Event
        self._lock = threading.Lock()
        self._stop = threading.Event()
        TORRENT_DIR.mkdir(parents=True, exist_ok=True)
        self.ses = lt.session({
            "user_agent": f"RapidGet/{VERSION} libtorrent/{lt.__version__}",
            "listen_interfaces": "0.0.0.0:6881,[::]:6881",
            "enable_dht": True,
            "enable_lsd": True,
            "enable_upnp": True,
            "enable_natpmp": True,
            "alert_mask": lt.alert_category.status | lt.alert_category.error | lt.alert_category.storage,
        })
        self.apply_limits()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="torrent-session")
        self._thread.start()

    def apply_limits(self):
        self.ses.apply_settings({
            "download_rate_limit": int(self.settings["torrent_down_limit"]) * 1024,
            "upload_rate_limit": int(self.settings["torrent_up_limit"]) * 1024,
        })

    def _loop(self):
        last_seed_check = 0.0
        while not self._stop.is_set():
            self.ses.wait_for_alert(500)
            for a in self.ses.pop_alerts():
                if isinstance(a, lt.save_resume_data_alert):
                    ih = str(a.params.info_hashes.get_best())
                    try:
                        tmp = resume_path(ih).with_suffix(".tmp")
                        tmp.write_bytes(lt.write_resume_data_buf(a.params))
                        os.replace(tmp, resume_path(ih))
                    except OSError:
                        pass
                    self._resume_done(ih)
                elif isinstance(a, lt.save_resume_data_failed_alert):
                    self._resume_done(_hash_of(a.handle))
            now = time.monotonic()
            if now - last_seed_check >= 1:
                last_seed_check = now
                self._update_seeding()

    def _resume_done(self, ih):
        with self._lock:
            evt = self._resume_waits.pop(ih, None)
        if evt:
            evt.set()

    def save_resume(self, handle, ih, wait=5.0):
        evt = threading.Event()
        with self._lock:
            self._resume_waits[ih] = evt
        handle.save_resume_data(lt.torrent_handle.save_info_dict)
        evt.wait(wait)

    def fetch_meta(self, magnet, cancelled, timeout=180):
        """Add a magnet without writing anything and wait for its metadata."""
        try:
            params = lt.parse_magnet_uri(magnet)
        except RuntimeError as e:
            raise TorrentError("This magnet link is not valid") from e
        trackers = list(params.trackers)
        params.save_path = str(TORRENT_DIR)
        params.flags |= lt.torrent_flags.upload_mode
        params.flags &= ~lt.torrent_flags.auto_managed
        params.flags &= ~lt.torrent_flags.paused
        handle = self.ses.add_torrent(params)
        try:
            start = time.monotonic()
            while not handle.status().has_metadata:
                if cancelled():
                    raise TorrentError("Cancelled")
                if time.monotonic() - start > timeout:
                    raise TorrentError("No peers sent the file list. The torrent may have no seeds right now.")
                time.sleep(0.3)
            return _meta_from_info(handle.torrent_file(), trackers)
        finally:
            self.ses.remove_torrent(handle)

    def _params_for(self, item):
        rp, tp = resume_path(item.info_hash), torrent_path(item.info_hash)
        if rp.exists():
            params = lt.read_resume_data(rp.read_bytes())
        elif tp.exists():
            params = lt.add_torrent_params()
            params.ti = lt.torrent_info(lt.bdecode(tp.read_bytes()))
        elif is_magnet(item.url):
            params = lt.parse_magnet_uri(item.url)
        else:
            raise TorrentError("The torrent data is missing. Add the torrent again.")
        if is_magnet(item.url):
            params.trackers = list(params.trackers) + [
                t for t in lt.parse_magnet_uri(item.url).trackers if t not in params.trackers]
        params.save_path = item.directory
        if item.file_priorities:
            params.file_priorities = list(item.file_priorities)
        params.flags &= ~lt.torrent_flags.auto_managed
        params.flags &= ~lt.torrent_flags.paused
        params.flags &= ~lt.torrent_flags.upload_mode
        return params

    def add(self, item):
        with self._lock:
            entry = self.seeding.pop(item.info_hash, None)
        if entry:
            return entry[1]
        os.makedirs(item.directory, exist_ok=True)
        return self.ses.add_torrent(self._params_for(item))

    def release(self, item, handle, save=True):
        if save:
            handle.pause()
            self.save_resume(handle, item.info_hash)
        self.ses.remove_torrent(handle)

    def seed_or_release(self, item, handle):
        mode = self.settings["seed_mode"]
        if mode == "stop" or (mode == "ratio" and self._ratio_reached(item)):
            self.release(item, handle, save=False)
            self._finish_seeding(item)
            return
        item.seeding = True
        with self._lock:
            self.seeding[item.info_hash] = (item, handle)

    def start_seeding(self, item):
        """Seed a finished torrent again, e.g. after an app restart."""
        try:
            handle = self.add(item)
        except (RuntimeError, TorrentError, OSError):
            item.seeding = False
            return
        item.seeding = True
        with self._lock:
            self.seeding[item.info_hash] = (item, handle)

    def stop_seeding(self, item):
        with self._lock:
            entry = self.seeding.pop(item.info_hash, None)
        if entry:
            self.release(item, entry[1], save=False)
        self._finish_seeding(item)

    def _finish_seeding(self, item):
        item.seeding = False
        item.upload_speed = 0.0
        item.peers = item.seeds = 0
        _remove_quietly(parts_path(item))
        self.on_change("changed", item)

    def _ratio_reached(self, item):
        target = float(self.settings["seed_ratio"])
        return bool(item.total) and item.uploaded / item.total >= target

    def _update_seeding(self):
        with self._lock:
            entries = list(self.seeding.values())
        mode = self.settings["seed_mode"]
        for item, handle in entries:
            try:
                s = handle.status()
            except RuntimeError:
                continue
            item.uploaded = s.all_time_upload
            item.upload_speed = float(s.upload_rate)
            item.peers, item.seeds = s.num_peers, s.num_seeds
            if mode == "stop" or (mode == "ratio" and self._ratio_reached(item)):
                self.stop_seeding(item)
            else:
                self.on_change("changed", item)

    def shutdown(self):
        with self._lock:
            entries = list(self.seeding.values())
            self.seeding.clear()
        for item, handle in entries:
            handle.pause()
            self.save_resume(handle, item.info_hash, wait=3)
        self._stop.set()
        self._thread.join(timeout=2)


class TorrentWorker(threading.Thread):
    def __init__(self, item, session, on_done):
        super().__init__(daemon=True, name=f"torrent-{item.id}")
        self.item = item
        self.session = session
        self.on_done = on_done
        self._stop_evt = threading.Event()

    def stop(self):
        self._stop_evt.set()

    def run(self):
        it = self.item
        handle = None
        try:
            it.status = "downloading"
            it.error = None
            handle = self.session.add(it)
            last_save = time.monotonic()
            while not self._stop_evt.is_set():
                s = handle.status()
                if s.errc.value():
                    raise TorrentError(s.errc.message())
                self._update(s, handle)
                if s.has_metadata and s.is_finished and s.state.name not in CHECKING:
                    break
                if time.monotonic() - last_save > 60:
                    last_save = time.monotonic()
                    handle.save_resume_data(lt.torrent_handle.save_info_dict)
                self._stop_evt.wait(0.5)
            if self._stop_evt.is_set():
                self.session.release(it, handle)
                it.status = "paused"
            else:
                it.downloaded = it.total
                it.status = "completed"
                it.finished = time.time()
                it.detail = None
                self.session.seed_or_release(it, handle)
        except Exception as e:  # noqa: BLE001
            if handle is not None:
                try:
                    self.session.release(it, handle)
                except RuntimeError:
                    pass
            it.status = "paused" if self._stop_evt.is_set() else "failed"
            it.error = None if it.status == "paused" else str(e) or "Torrent error"
        finally:
            it.speed, it.eta = 0.0, None
            if not it.seeding:
                it.peers = it.seeds = 0
            self.on_done(it)

    def _update(self, s, handle):
        it = self.item
        state = s.state.name
        if state in CHECKING:
            it.detail = f"Checking {s.progress * 100:.0f}%"
        elif state == "downloading_metadata":
            it.detail = "Getting file list"
        elif s.num_peers == 0:
            it.detail = "Finding peers"
        else:
            it.detail = None
        if s.has_metadata:
            # total_wanted counts whole pieces, so a piece shared with a skipped file would overstate the size.
            prio = it.file_priorities or [1] * len(it.torrent_files)
            done = handle.file_progress(lt.torrent_handle.piece_granularity)
            it.total = sum(f[1] for f, p in zip(it.torrent_files, prio) if p) or s.total_wanted
            it.downloaded = sum(d for d, p in zip(done, prio) if p)
        it.uploaded = s.all_time_upload
        it.speed = float(s.download_rate)
        it.upload_speed = float(s.upload_rate)
        it.peers, it.seeds = s.num_peers, s.num_seeds
        if it.total and it.speed > 1:
            it.eta = (it.total - it.downloaded) / it.speed
        else:
            it.eta = None


def save_torrent_data(meta):
    TORRENT_DIR.mkdir(parents=True, exist_ok=True)
    path = torrent_path(meta.info_hash)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(meta.torrent_data)
    os.replace(tmp, path)
