"""Application: single instance, browser bridge, download manager, tray and timers."""

import datetime
import getpass
import hashlib
import json
import os
import signal
import sys
import time
import urllib.parse

from PySide6.QtCore import QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox, QSystemTrayIcon

from . import APP_ID, APP_NAME, VERSION, platform, updater
from .config import DATA_DIR, Settings
from .manager import DownloadManager
from .qt import icons, tasks, theme
from .server import Bridge
from .torrent import is_magnet, looks_like_torrent_url


def headers_from(data, cookies=False):
    h = {}
    if data.get("referrer"):
        h["Referer"] = data["referrer"]
    if data.get("userAgent"):
        h["User-Agent"] = data["userAgent"]
    if cookies and data.get("cookies"):
        h["Cookie"] = data["cookies"]
    return h


def _instance_name():
    # Tied to the data folder, so test instances with their own XDG dirs don't
    # forward to the user's real instance.
    digest = hashlib.sha1(str(DATA_DIR).encode()).hexdigest()[:10]
    return f"rapidget-{getpass.getuser()}-{digest}"


class RapidGetApp(QApplication):
    # Both come from worker threads; Qt queues them to the UI thread.
    bridge_request = Signal(str, object)
    manager_changed = Signal(str, object)

    def __init__(self, argv):
        super().__init__(argv)
        self.setApplicationName(APP_NAME)
        self.setApplicationVersion(VERSION)
        self.setDesktopFileName(APP_ID)
        self.setWindowIcon(icons.app_icon())
        self.setQuitOnLastWindowClosed(False)
        self.setStyle("Fusion")
        theme.apply(self)
        self.styleHints().colorSchemeChanged.connect(lambda *_: theme.apply(self))
        tasks.init()

        self.window = None
        self.settings = None
        self.manager = None
        self.bridge = None
        self.tray = None
        self.popups = set()
        self._dialogs = {}
        self.quitting = False
        self._told_background = False
        self._told_old_extension = False
        self._ticks = 0
        self._schedule_minute = None
        self._countdown = None
        self._update_dialog = None

    def forward_to_running(self, args):
        """Hand args to an already running instance. True if one was found."""
        sock = QLocalSocket()
        sock.connectToServer(_instance_name())
        if not sock.waitForConnected(1000):
            return False
        sock.write(json.dumps(args).encode())
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()
        return True

    def start(self, args):
        self._listen()
        self.settings = Settings()
        self.manager = DownloadManager(self.settings)
        self.manager_changed.connect(self._on_manager_event)
        self.manager.listeners.append(self.manager_changed.emit)
        self.bridge_request.connect(self._on_bridge)
        self.bridge = Bridge(self.settings, self.bridge_request.emit)
        self.bridge.start()
        self._setup_tray()
        self.aboutToQuit.connect(self._shutdown)
        self.commitDataRequest.connect(lambda *_: setattr(self, "quitting", True))

        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        if updater.supported():
            QTimer.singleShot(5000, self.check_for_updates)
            self.update_timer = QTimer(self, interval=24 * 3600 * 1000)
            self.update_timer.timeout.connect(self.check_for_updates)
            self.update_timer.start()
        self.handle_args(args)

    def _listen(self):
        name = _instance_name()
        self.ipc = QLocalServer(self)
        self.ipc.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not self.ipc.listen(name):
            QLocalServer.removeServer(name)    # stale socket left by a crash
            self.ipc.listen(name)
        self.ipc.newConnection.connect(self._on_ipc)

    def _on_ipc(self):
        while self.ipc.hasPendingConnections():
            sock = self.ipc.nextPendingConnection()
            buf = bytearray()

            def read(sock=sock, buf=buf):
                buf.extend(bytes(sock.readAll()))

            def done(sock=sock, buf=buf):
                read()
                sock.deleteLater()
                try:
                    args = json.loads(buf.decode() or "[]")
                except ValueError:
                    return
                self.handle_args([str(a) for a in args] if isinstance(args, list) else [])
            sock.readyRead.connect(read)
            sock.disconnected.connect(done)

    def handle_args(self, args):
        targets = []
        for a in args:
            if a.startswith("file://"):
                a = urllib.parse.unquote(urllib.parse.urlsplit(a).path)
            if a.startswith(("http://", "https://")) or is_magnet(a):
                targets.append(a)
            elif a.lower().endswith(".torrent") and os.path.isfile(a):
                targets.append(os.path.abspath(a))
        for target in targets:
            self.open_popup(target)
        if not targets and "--background" not in args:
            self.present_window()

    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            platform.set_tray(None)
            return
        self.tray_menu = QMenu()
        self.tray_menu.addAction("Show RapidGet", self.present_window)
        self.tray_menu.addAction("Add URL...", self.show_add_url)
        self.tray_menu.addAction("Open Torrent File...", self.show_open_torrent)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("Pause All", self.manager.pause_all)
        self.tray_menu.addAction("Resume All", self.manager.resume_all)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("Start Queue", self.manager.start_queue)
        self.tray_menu.addAction("Stop Queue", self.manager.stop_queue)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("Quit", self.really_quit)
        self.tray = QSystemTrayIcon(icons.app_icon(), self)
        self.tray.setToolTip(APP_NAME)
        self.tray.setContextMenu(self.tray_menu)
        self.tray_menu.triggered.connect(lambda *_: platform.end_startup())
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()
        platform.set_tray(self.tray)

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.present_window()
        platform.end_startup()

    def _shutdown(self):
        self.timer.stop()
        if self.window:
            self.window.save_geometry()
        self.manager.shutdown()
        self.bridge.stop()
        self.ipc.close()
        if self.tray:
            self.tray.hide()

    def really_quit(self):
        # Qt 6 asks every window to close on quit(); the main window only hides
        # itself unless this is set.
        self.quitting = True
        self.quit()

    def _tick(self):
        self.manager.tick()
        self._check_schedule()
        if self.window and self.window.isVisible():
            self.window.refresh()
        self._ticks += 1
        if self._ticks % 2 == 0:
            try:
                self.manager.save()
            except OSError:
                pass

    def _check_schedule(self):
        now = datetime.datetime.now()
        minute = now.strftime("%Y-%m-%d %H:%M")
        if minute == self._schedule_minute:
            return
        self._schedule_minute = minute
        s, hm = self.settings, now.strftime("%H:%M")
        if s["schedule_start"] and hm == s["schedule_start_time"] and now.weekday() in s["schedule_days"]:
            if self.manager.start_queue():
                platform.notify("Queue started", "The scheduler started your queued downloads.",
                                on_click=self.present_window, tag="queue")
        if s["schedule_stop"] and hm == s["schedule_stop_time"] and self.manager.queue_running:
            self.manager.stop_queue()
            platform.notify("Queue stopped", "The scheduler paused your queued downloads.",
                            on_click=self.present_window, tag="queue")

    def next_scheduled_start(self):
        """Short text like "today 02:00" for the status bar, or None."""
        s = self.settings
        if not s["schedule_start"] or not s["schedule_days"]:
            return None
        now = datetime.datetime.now()
        hour, minute = map(int, s["schedule_start_time"].split(":"))
        for offset in range(8):
            day = now + datetime.timedelta(days=offset)
            at = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if at > now and day.weekday() in s["schedule_days"]:
                when = {0: "today", 1: "tomorrow"}.get(offset, at.strftime("%a"))
                return f"{when} {s['schedule_start_time']}"
        return None

    def _on_queue_done(self):
        action = self.settings["queue_done_action"]
        if action in ("sleep", "shutdown"):
            from .qt.dialogs import PowerCountdown
            self._countdown = PowerCountdown(action, lambda: platform.power_action(action))
            self._countdown.show()
            QTimer.singleShot(80, lambda: platform.raise_window(self._countdown))
        elif action == "quit":
            self.really_quit()
        else:
            platform.notify("Queue finished", "All downloads in the queue are done.",
                            on_click=self.present_window, tag="queue")

    def check_for_updates(self, manual=False):
        if self._update_dialog and self._update_dialog.isVisible():
            self._update_dialog.raise_()
            self._update_dialog.activateWindow()
            return
        if not manual and (not self.settings["check_app_updates"]
                           or time.time() < self.settings["update_remind_after"]):
            return
        tasks.run_in_thread(updater.check, lambda release, err: self._on_update_checked(release, err, manual))

    def _on_update_checked(self, release, err, manual):
        parent = self.window if self.window and self.window.isVisible() else None
        if err is not None:
            if manual:
                QMessageBox.warning(parent, "Check for Updates", f"Couldn't check for updates: {err}")
            return
        if release is None:
            if manual:
                QMessageBox.information(parent, "Check for Updates",
                                        f"You have the latest version of {APP_NAME} ({VERSION}).")
            return
        if self._update_dialog and self._update_dialog.isVisible():
            return
        from .qt.update import UpdateDialog
        self._update_dialog = self._show_popup(UpdateDialog(self, release))
        QTimer.singleShot(80, lambda: platform.raise_window(self._update_dialog, keep_above=False))

    def present_window(self):
        if not self.window:
            from .qt.mainwindow import MainWindow
            self.window = MainWindow(self)
        if self.window.isMinimized():
            self.window.showNormal()
        self.window.show()
        self.window.refresh()
        QTimer.singleShot(80, lambda: platform.raise_window(self.window, keep_above=False))
        return self.window

    def on_main_window_hidden(self):
        if not self._told_background:
            self._told_background = True
            where = "the tray icon menu" if self.tray else "the File menu"
            platform.notify("RapidGet is still running",
                            f"Downloads and the browser button keep working. Use Quit in {where} to exit.",
                            tag="background")

    def toast(self, text):
        if self.window and self.window.isVisible():
            self.window.toast(text)

    def _on_manager_event(self, event, item):
        if self.window:
            self.window.on_manager_event(event, item)
        if event == "queue_done":
            self._on_queue_done()
            return
        if event == "verified":
            if item.checksum_state == "ok":
                platform.notify("Checksum OK", f"{item.display_name} is complete and not damaged.",
                                tag=f"sum-{item.id}")
            else:
                platform.notify("Checksum failed", f"{item.display_name} is damaged or not the expected file. "
                                "Delete it and download it again.", on_click=self.present_window,
                                tag=f"sum-{item.id}")
            return
        if not self.settings["notify_on_complete"]:
            return
        if event == "finished":
            platform.notify("Download complete", item.display_name,
                            on_click=lambda: self.open_file(item),
                            buttons=[("Open", lambda: self.open_file(item)),
                                     ("Show in Folder", lambda: self.show_in_folder(item))],
                            tag=f"done-{item.id}")
        elif event == "changed" and item.status == "failed":
            platform.notify("Download failed", f"{item.display_name}\n{item.error or ''}",
                            on_click=self.present_window, tag=f"fail-{item.id}")

    def _on_bridge(self, kind, data):
        # Never bring up the main window from here; only the popup comes to the front.
        headers = headers_from(data, cookies=(kind in ("download", "torrent")))
        if kind == "torrent":
            self.open_torrent_popup(data["url"], headers=headers)
        elif kind == "download":
            name = os.path.basename(data.get("filename") or "") or None
            if (name or "").lower().endswith(".torrent") or looks_like_torrent_url(data["url"]):
                self.open_torrent_popup(data["url"], headers=headers)
            elif self.settings["confirm_downloads"]:
                self.open_popup(data["url"], kind="file", headers=headers, suggested_name=name)
            else:
                self.manager.add_http(data["url"], headers=headers, suggested_name=name, from_browser=True)
                platform.notify("Download started", name or data["url"], on_click=self.present_window,
                                tag="started")
        elif kind == "video":
            if not data.get("ext") and not self._told_old_extension:
                self._told_old_extension = True   # an old copy of the extension is still loaded
                platform.notify("Reload the RapidGet browser extension",
                                "Open chrome://extensions and click the reload icon on RapidGet Integration.",
                                tag="old-extension")
            self.open_popup(data.get("pageUrl") or data["url"], kind="video", headers=headers,
                            direct_src=data.get("src"), title_hint=data.get("title"))

    def open_popup(self, url, **kw):
        if is_magnet(url) or not url.startswith(("http://", "https://")) or looks_like_torrent_url(url):
            return self.open_torrent_popup(url, headers=kw.get("headers"))
        from .qt.popup import DownloadPopup
        return self._show_popup(DownloadPopup(self, url, **kw))

    def open_torrent_popup(self, source, headers=None):
        """source: a magnet link, a .torrent URL or a local .torrent path."""
        from .qt.torrent_popup import TorrentPopup
        return self._show_popup(TorrentPopup(self, source, headers=headers))

    def _show_popup(self, popup):
        self.popups.add(popup)
        popup.finished.connect(lambda *_: self.popups.discard(popup))
        popup.show()
        return popup

    def show_open_torrent(self):
        parent = self.window if self.window and self.window.isVisible() else None
        paths, _ = QFileDialog.getOpenFileNames(parent, "Open Torrent File", os.path.expanduser("~"),
                                                "Torrent files (*.torrent)")
        for path in paths:
            self.open_torrent_popup(path)

    def _show_dialog(self, key, factory):
        dlg = self._dialogs.get(key)
        if dlg is None or not dlg.isVisible():
            dlg = factory(self.present_window())
            self._dialogs[key] = dlg
            dlg.finished.connect(lambda *_: self._dialogs.pop(key, None))
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def show_add_url(self, url=""):
        if url:
            self.open_popup(url)
            return
        from .qt.dialogs import AddUrlDialog
        self._show_dialog("add", lambda parent: AddUrlDialog(self, parent))

    def show_playlist(self, url=""):
        from .qt.playlist import PlaylistDialog
        return self._show_popup(PlaylistDialog(self, url))

    def show_scheduler(self):
        from .qt.dialogs import SchedulerDialog
        self._show_dialog("scheduler", lambda parent: SchedulerDialog(self, parent))

    def show_preferences(self):
        from .qt.dialogs import PreferencesDialog
        self._show_dialog("prefs", lambda parent: PreferencesDialog(self, parent))

    def show_extension_help(self):
        from .qt.dialogs import ExtensionHelpDialog
        self._show_dialog("extension", lambda parent: ExtensionHelpDialog(self, parent))

    def show_about(self):
        from .qt.dialogs import AboutDialog
        self._show_dialog("about", AboutDialog)

    def open_download_dir(self):
        path = self.settings["download_dir"]
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            pass
        platform.open_file(path)

    def open_file(self, item):
        if item.path and os.path.exists(item.path):
            platform.open_file(item.path)
        else:
            self.toast("File not found. It may have been moved or deleted")

    def show_in_folder(self, item):
        if item.path and os.path.exists(item.path):
            platform.show_in_folder(item.path)
        elif item.directory and os.path.isdir(item.directory):
            platform.open_file(item.directory)


def main():
    app = RapidGetApp(sys.argv)
    args = sys.argv[1:]
    if app.forward_to_running(args):
        return 0
    app.start(args)
    if hasattr(signal, "SIGTERM"):
        # Python runs this between Qt events; the 1 s tick timer guarantees there are some.
        signal.signal(signal.SIGTERM, lambda *_: app.really_quit())
    return app.exec()
