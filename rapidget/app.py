"""Application entry point."""

import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, VERSION  # noqa: E402
from .config import Settings  # noqa: E402
from .manager import DownloadManager  # noqa: E402
from .server import Bridge  # noqa: E402

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def headers_from(data, cookies=False):
    h = {}
    if data.get("referrer"):
        h["Referer"] = data["referrer"]
    if data.get("userAgent"):
        h["User-Agent"] = data["userAgent"]
    if cookies and data.get("cookies"):
        h["Cookie"] = data["cookies"]
    return h


class RapidGetApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = None
        self.settings = None
        self.manager = None
        self.bridge = None
        self._told_background = False
    def do_startup(self):
        Adw.Application.do_startup(self)
        icon_dir = os.path.join(PROJECT_DIR, "data", "icons")
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        theme.add_search_path(icon_dir)
        GLib.set_application_name(APP_NAME)

        self.settings = Settings()
        self.manager = DownloadManager(self.settings)
        self.manager.listeners.append(self._on_manager_event_thread)
        self.bridge = Bridge(self.settings, self._on_bridge_thread)
        self.bridge.start()

        for name, cb, accel in [
            ("add-url", lambda *_: self.show_add_url(), "<Ctrl>n"),
            ("preferences", lambda *_: self.show_preferences(), "<Ctrl>comma"),
            ("extension-help", lambda *_: self.show_extension_help(), None),
            ("about", lambda *_: self.show_about(), None),
            ("clear-completed", lambda *_: self.manager.clear_completed(), None),
            ("open-download-dir", lambda *_: self.open_path(self.settings["download_dir"]), None),
            ("quit", lambda *_: self.really_quit(), "<Ctrl>q"),
            ("show", lambda *_: self.present_window(), None),
        ]:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)
            if accel:
                self.set_accels_for_action(f"app.{name}", [accel])
        for name, cb in [("open-item", self._open_item_action), ("folder-item", self._folder_item_action)]:
            act = Gio.SimpleAction.new(name, GLib.VariantType.new("s"))
            act.connect("activate", cb)
            self.add_action(act)
        self.set_accels_for_action("window.close", ["<Ctrl>w"])

        self.hold()  # keep running in the background when the window is closed
        GLib.timeout_add(500, self._tick)

    def do_command_line(self, cmdline):
        args = cmdline.get_arguments()[1:]
        urls = [a for a in args if a.startswith(("http://", "https://"))]
        if "--background" not in args or urls:
            self.present_window()
        for u in urls:
            self.show_add_url(u)
        return 0

    def do_shutdown(self):
        if self.manager:
            self.manager.shutdown()
        if self.bridge:
            self.bridge.stop()
        Adw.Application.do_shutdown(self)

    def really_quit(self):
        self.quit()

    def _tick(self):
        self.manager.tick()
        if self.window and self.window.get_visible():
            self.window.refresh()
        self._save_counter = getattr(self, "_save_counter", 0) + 1
        if self._save_counter % 4 == 0:
            try:
                self.manager.save()
            except OSError:
                pass
        return True
    def present_window(self):
        if not self.window:
            from .ui.window import MainWindow
            self.window = MainWindow(self)
            self.window.connect("close-request", self._on_close_request)
        self.window.present()
        return self.window

    def _on_close_request(self, win):
        win.set_visible(False)
        if not self._told_background:
            self._told_background = True
            n = Gio.Notification.new("RapidGet is still running")
            n.set_body("Downloads and the browser button keep working. Use Quit in the menu to exit.")
            self.send_notification("background", n)
        return True
    def _on_manager_event_thread(self, event, item):
        GLib.idle_add(self._on_manager_event, event, item)

    def _on_manager_event(self, event, item):
        if self.window:
            self.window.on_manager_event(event, item)
        if event == "finished" and self.settings["notify_on_complete"]:
            n = Gio.Notification.new("Download complete")
            n.set_body(item.display_name)
            n.set_default_action_and_target("app.open-item", GLib.Variant("s", item.id))
            n.add_button_with_target("Open", "app.open-item", GLib.Variant("s", item.id))
            n.add_button_with_target("Show in Folder", "app.folder-item", GLib.Variant("s", item.id))
            self.send_notification(f"done-{item.id}", n)
        elif event == "changed" and item.status == "failed" and self.settings["notify_on_complete"]:
            n = Gio.Notification.new("Download failed")
            n.set_body(f"{item.display_name}\n{item.error or ''}")
            n.set_default_action("app.show")
            self.send_notification(f"fail-{item.id}", n)
        return False

    def _on_bridge_thread(self, kind, data):
        GLib.idle_add(self._on_bridge, kind, data)

    def _on_bridge(self, kind, data):
        # Never bring up the main window here: GNOME won't raise a background
        # app's window, but a brand-new popup window does come to the front.
        from .ui.popup import DownloadPopup
        headers = headers_from(data, cookies=(kind == "download"))
        if kind == "download":
            name = os.path.basename(data.get("filename") or "") or None
            if self.settings["confirm_downloads"]:
                DownloadPopup(self, data["url"], kind="file", headers=headers,
                              suggested_name=name).present()
            else:
                self.manager.add_http(data["url"], headers=headers, suggested_name=name,
                                      from_browser=True)
                n = Gio.Notification.new("Download started")
                n.set_body(name or data["url"])
                n.set_default_action("app.show")
                self.send_notification("started", n)
        elif kind == "video":
            if not data.get("ext") and not getattr(self, "_told_old_ext", False):
                self._told_old_ext = True   # an old copy of the extension is still loaded
                n = Gio.Notification.new("Reload the RapidGet browser extension")
                n.set_body("Open chrome://extensions and click ↻ on RapidGet Integration.")
                self.send_notification("old-extension", n)
            DownloadPopup(self, data.get("pageUrl") or data["url"], kind="video", headers=headers,
                          direct_src=data.get("src"), title_hint=data.get("title")).present()
        return False
    def show_add_url(self, url=""):
        from .ui.dialogs import AddUrlDialog
        if url:      # link given (command line): go straight to the info window
            from .ui.popup import DownloadPopup
            DownloadPopup(self, url).present()
            return
        AddUrlDialog(self).present(self.present_window())

    def show_preferences(self):
        from .ui.dialogs import PreferencesDialog
        PreferencesDialog(self).present(self.present_window())

    def show_extension_help(self):
        from .ui.dialogs import ExtensionHelpDialog
        ExtensionHelpDialog(self).present(self.present_window())

    def show_about(self):
        about = Adw.AboutDialog(
            application_name=APP_NAME, application_icon="rapidget", version=VERSION,
            developer_name="Hasnain Raza",
            comments="Multi-connection download manager with video support for Ubuntu.",
            license_type=Gtk.License.MIT_X11)
        about.present(self.present_window())
    def _find(self, item_id):
        return next((i for i in self.manager.items if i.id == item_id), None)

    def _open_item_action(self, _a, param):
        it = self._find(param.get_string())
        if it:
            self.open_file(it)

    def _folder_item_action(self, _a, param):
        it = self._find(param.get_string())
        if it:
            self.show_in_folder(it)

    def open_path(self, path):
        if path and os.path.exists(path):
            Gtk.FileLauncher.new(Gio.File.new_for_path(path)).launch(self.window, None, None)

    def open_file(self, item):
        if item.path and os.path.exists(item.path):
            self.open_path(item.path)
        elif self.window:
            self.window.toast("File not found. It may have been moved or deleted")

    def show_in_folder(self, item):
        if item.path and os.path.exists(item.path):
            Gtk.FileLauncher.new(Gio.File.new_for_path(item.path)).open_containing_folder(
                self.window, None, None)
        elif item.directory and os.path.isdir(item.directory):
            self.open_path(item.directory)


def main():
    # Becomes the X11 WM_CLASS / Wayland app_id. Without it the window is "python3",
    # GNOME can't match it to the .desktop file and the launch spinner never stops.
    GLib.set_prgname(APP_ID)
    app = RapidGetApp()
    return app.run(sys.argv)
