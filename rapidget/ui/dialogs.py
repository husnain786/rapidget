"""Add-URL dialog, preferences and extension help."""

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402


PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXTENSION_DIR = os.path.join(PROJECT_DIR, "extension")
AUTOSTART_FILE = os.path.expanduser("~/.config/autostart/rapidget.desktop")
SYSTEM_AUTOSTART = "/etc/xdg/autostart/rapidget.desktop"   # shipped by the .deb


def run_in_thread(fn, on_done):
    """Run fn() in a thread, then on_done(result, error) on the UI thread."""
    def target():
        try:
            res, err = fn(), None
        except Exception as e:  # noqa: BLE001
            res, err = None, e
        GLib.idle_add(lambda: (on_done(res, err), False)[1])
    threading.Thread(target=target, daemon=True).start()
class AddUrlDialog(Adw.Dialog):
    def __init__(self, app, url=""):
        super().__init__(title="Add Download", content_width=520)
        self.app = app
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        self.set_child(tv)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                      margin_top=12, margin_bottom=18, margin_start=18, margin_end=18)
        tv.set_content(box)
        group = Adw.PreferencesGroup(
            description="Paste a link to a file (PDF, ZIP, ISO…) or a video page (YouTube, etc.).")
        self.entry = Adw.EntryRow(title="URL")
        self.entry.connect("entry-activated", self._go)
        group.add(self.entry)
        box.append(group)

        self.error = Gtk.Label(wrap=True, xalign=0, visible=False)
        self.error.add_css_class("error")
        box.append(self.error)

        self.btn = Gtk.Button(label="Download", halign=Gtk.Align.END)
        self.btn.add_css_class("suggested-action")
        self.btn.add_css_class("pill")
        self.btn.connect("clicked", self._go)
        box.append(self.btn)

        if url:
            self.entry.set_text(url)
        else:
            clip = Gdk.Display.get_default().get_clipboard()
            clip.read_text_async(None, self._on_clip)

    def _on_clip(self, clip, res):
        try:
            text = (clip.read_text_finish(res) or "").strip()
        except GLib.Error:
            return
        if text.startswith(("http://", "https://")) and "\n" not in text and not self.entry.get_text():
            self.entry.set_text(text)
            self.entry.grab_focus()

    def _go(self, *_):
        url = self.entry.get_text().strip()
        if not url.startswith(("http://", "https://")):
            self._show_error("Please enter a link starting with http:// or https://")
            return
        self.close()
        from .popup import DownloadPopup
        DownloadPopup(self.app, url).present()

    def _show_error(self, msg):
        self.error.set_label(msg)
        self.error.set_visible(True)
class PreferencesDialog(Adw.PreferencesDialog):
    def __init__(self, app):
        super().__init__(title="Preferences")
        self.app = app
        s = app.settings
        page = Adw.PreferencesPage(title="General", icon_name="preferences-system-symbolic")
        self.add(page)

        g = Adw.PreferencesGroup(title="Saving")
        page.add(g)
        self.dir_row = Adw.ActionRow(title="Download folder", subtitle=s["download_dir"])
        pick = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER)
        pick.add_css_class("flat")
        pick.connect("clicked", self._pick_dir)
        self.dir_row.add_suffix(pick)
        self.dir_row.set_activatable_widget(pick)
        g.add(self.dir_row)
        cat = Adw.SwitchRow(title="Sort into folders",
                            subtitle="Videos, Music, Documents, Compressed, Programs…",
                            active=s["categorize"])
        cat.connect("notify::active", lambda r, _p: s.__setitem__("categorize", r.get_active()))
        g.add(cat)

        g2 = Adw.PreferencesGroup(title="Speed")
        page.add(g2)
        conns = Adw.SpinRow.new_with_range(1, 32, 1)
        conns.set_title("Connections per download")
        conns.set_subtitle("More connections = faster on most servers")
        conns.set_value(s["connections"])
        conns.connect("notify::value", lambda r, _p: s.__setitem__("connections", int(r.get_value())))
        g2.add(conns)
        active = Adw.SpinRow.new_with_range(1, 10, 1)
        active.set_title("Downloads at the same time")
        active.set_value(s["max_active"])

        def set_active(r, _p):
            s["max_active"] = int(r.get_value())
            app.manager.schedule()
        active.connect("notify::value", set_active)
        g2.add(active)

        g3 = Adw.PreferencesGroup(title="Integration")
        page.add(g3)
        cap = Adw.SwitchRow(title="Take over browser downloads",
                            subtitle="Files you download in Chrome/Brave go to RapidGet",
                            active=s["browser_capture"])
        cap.connect("notify::active", lambda r, _p: s.__setitem__("browser_capture", r.get_active()))
        g3.add(cap)
        conf = Adw.SwitchRow(title="Ask before each browser download",
                             subtitle="Show the Download File Info window (name, folder, Start / Later)",
                             active=s["confirm_downloads"])
        conf.connect("notify::active", lambda r, _p: s.__setitem__("confirm_downloads", r.get_active()))
        g3.add(conf)
        notif = Adw.SwitchRow(title="Notify when a download finishes", active=s["notify_on_complete"])
        notif.connect("notify::active", lambda r, _p: s.__setitem__("notify_on_complete", r.get_active()))
        g3.add(notif)
        auto = Adw.SwitchRow(title="Start at login (in background)",
                             subtitle="Needed so the browser button works right away",
                             active=autostart_enabled())
        auto.connect("notify::active", lambda r, _p: set_autostart(r.get_active()))
        g3.add(auto)

    def _pick_dir(self, *_):
        dlg = Gtk.FileDialog(title="Choose download folder")

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self.app.settings["download_dir"] = f.get_path()
                self.dir_row.set_subtitle(f.get_path())
        dlg.select_folder(self.app.window, None, done)


def autostart_enabled() -> bool:
    try:
        with open(AUTOSTART_FILE) as f:
            return "Hidden=true" not in f.read()
    except OSError:
        return os.path.exists(SYSTEM_AUTOSTART)


def set_autostart(enabled: bool):
    # A user file always wins over the system-wide one, so write Hidden=true to
    # turn off the .deb's /etc/xdg/autostart entry instead of just deleting ours.
    if not enabled and not os.path.exists(SYSTEM_AUTOSTART):
        try:
            os.remove(AUTOSTART_FILE)
        except OSError:
            pass
        return
    os.makedirs(os.path.dirname(AUTOSTART_FILE), exist_ok=True)
    launcher = os.path.join(PROJECT_DIR, "bin", "rapidget")
    with open(AUTOSTART_FILE, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=RapidGet\n"
                f"Exec={launcher} --background\nIcon=rapidget\n"
                "X-GNOME-Autostart-enabled=true\nNoDisplay=true\n"
                f"Hidden={'false' if enabled else 'true'}\n")
class ExtensionHelpDialog(Adw.Dialog):
    def __init__(self, app):
        super().__init__(title="Browser Extension", content_width=540)
        self.app = app
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        self.set_child(tv)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                      margin_top=6, margin_bottom=18, margin_start=18, margin_end=18)
        tv.set_content(box)

        intro = Gtk.Label(wrap=True, xalign=0, label=(
            "The extension adds a ⬇ Download button on top of videos and sends your browser "
            "downloads to RapidGet. Install it once in Chrome or Brave:"))
        box.append(intro)

        steps = Adw.PreferencesGroup()
        for i, (t, sub) in enumerate([
            ("Open the extensions page", "Chrome: chrome://extensions   ·   Brave: brave://extensions"),
            ("Turn on “Developer mode”", "Switch in the top-right corner"),
            ("Click “Load unpacked”", "Then choose the folder below"),
            ("Pin it (optional)", "Puzzle icon → pin RapidGet for the on/off popup"),
        ], 1):
            r = Adw.ActionRow(title=f"{i}. {t}", subtitle=sub)
            steps.add(r)
        box.append(steps)

        path_group = Adw.PreferencesGroup(title="Extension folder")
        prow = Adw.ActionRow(title=EXTENSION_DIR)
        prow.add_css_class("monospace")
        copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Copy path")
        copy.add_css_class("flat")
        copy.connect("clicked", self._copy)
        prow.add_suffix(copy)
        path_group.add(prow)
        box.append(path_group)

        status = Gtk.Label(xalign=0, wrap=True)
        status.add_css_class("caption")
        status.add_css_class("dim-label")
        status.set_label("RapidGet must be running (it can run in the background) for the "
                         "button to work. Turn on “Start at login” in Preferences.")
        box.append(status)

    def _copy(self, *_):
        Gdk.Display.get_default().get_clipboard().set(EXTENSION_DIR)
        self.app.window.toast("Folder path copied")
