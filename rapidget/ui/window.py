"""Main window."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk  # noqa: E402

from .. import APP_NAME  # noqa: E402
from ..config import ffmpeg_path  # noqa: E402
from ..utils import human_size  # noqa: E402
from .rows import DownloadRow  # noqa: E402

FILTERS = [
    ("all", "All", "folder-download-symbolic"),
    ("active", "Active", "media-playback-start-symbolic"),
    ("completed", "Done", "object-select-symbolic"),
]


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME, default_width=860, default_height=600)
        self.app = app
        self.rows = {}
        self.filter = "all"

        self.toasts = Adw.ToastOverlay()
        view = Adw.ToolbarView()
        self.toasts.set_child(view)
        self.set_content(self.toasts)

        # ---- header bar
        header = Adw.HeaderBar()
        add_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add URL (Ctrl+N)")
        add_btn.add_css_class("suggested-action")
        add_btn.set_action_name("app.add-url")
        header.pack_start(add_btn)

        resume_all = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text="Resume all")
        resume_all.connect("clicked", lambda *_: app.manager.resume_all())
        pause_all = Gtk.Button(icon_name="media-playback-pause-symbolic", tooltip_text="Pause all")
        pause_all.connect("clicked", lambda *_: app.manager.pause_all())
        header.pack_start(resume_all)
        header.pack_start(pause_all)

        switcher = Gtk.Box(css_classes=["linked"])
        first = None
        for key, label, _icon in FILTERS:
            b = Gtk.ToggleButton(label=label)
            if first:
                b.set_group(first)
            else:
                first = b
                b.set_active(True)
            b.connect("toggled", self._on_filter, key)
            switcher.append(b)
        header.set_title_widget(switcher)

        menu = Gio.Menu()
        sec1 = Gio.Menu()
        sec1.append("Clear Completed", "app.clear-completed")
        sec1.append("Open Download Folder", "app.open-download-dir")
        menu.append_section(None, sec1)
        sec2 = Gio.Menu()
        sec2.append("Browser Extension Setup", "app.extension-help")
        sec2.append("Preferences", "app.preferences")
        sec2.append("About RapidGet", "app.about")
        menu.append_section(None, sec2)
        sec3 = Gio.Menu()
        sec3.append("Quit", "app.quit")
        menu.append_section(None, sec3)
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       primary=True, tooltip_text="Main menu"))
        view.add_top_bar(header)

        # ---- banners
        self.ffmpeg_banner = Adw.Banner(
            title="ffmpeg is not installed: HD video (720p+) and MP3 are unavailable. "
                  "Run: sudo apt install ffmpeg",
            button_label="Check again")
        self.ffmpeg_banner.connect("button-clicked", lambda *_: self.update_banners())
        view.add_top_bar(self.ffmpeg_banner)
        self.bridge_banner = Adw.Banner(title="")
        view.add_top_bar(self.bridge_banner)

        # ---- content
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        empty = Adw.StatusPage(
            icon_name="folder-download-symbolic",
            title="No downloads yet",
            description="Click + to paste a link, or use the ⬇ button on videos in Chrome/Brave.")
        btn = Gtk.Button(label="Add URL", halign=Gtk.Align.CENTER, action_name="app.add-url")
        btn.add_css_class("pill")
        btn.add_css_class("suggested-action")
        empty.set_child(btn)
        self.stack.add_named(empty, "empty")

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        self.listbox.set_filter_func(self._filter_func)
        self.listbox.connect("row-activated", self._on_row_activated)
        clamp = Adw.Clamp(maximum_size=1000, child=self.listbox,
                          margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        scroller = Gtk.ScrolledWindow(child=clamp, vexpand=True)
        self.stack.add_named(scroller, "list")
        view.set_content(self.stack)

        # ---- status bar
        self.statusbar = Gtk.Label(xalign=0, margin_start=14, margin_end=14,
                                   margin_top=6, margin_bottom=6)
        self.statusbar.add_css_class("caption")
        self.statusbar.add_css_class("dim-label")
        view.add_bottom_bar(self.statusbar)

        for it in app.manager.items:
            self._add_row(it, prepend=False)
        self._update_empty()
        self.update_banners()
    def _add_row(self, item, prepend=True):
        if item.id in self.rows:
            return
        row = DownloadRow(item, self)
        self.rows[item.id] = row
        if prepend:
            self.listbox.prepend(row)
        else:
            self.listbox.append(row)

    def on_manager_event(self, event, item):
        if event == "added":
            self._add_row(item)
        elif event == "removed":
            row = self.rows.pop(item.id, None)
            if row:
                self.listbox.remove(row)
        else:
            row = self.rows.get(item.id)
            if row:
                row.update()
        self.listbox.invalidate_filter()
        self._update_empty()

    def _update_empty(self):
        self.stack.set_visible_child_name("list" if self.rows else "empty")

    def refresh(self):
        for row in self.rows.values():
            if row.item.status not in ("completed",) or row.item.speed:
                row.update()
        mgr = self.app.manager
        active = [i for i in mgr.items if i.status in ("downloading", "merging", "probing")]
        speed = sum(i.speed for i in active)
        queued = sum(1 for i in mgr.items if i.status == "queued")
        parts = [f"{len(active)} active"]
        if queued:
            parts.append(f"{queued} queued")
        if active:
            parts.append(f"{human_size(speed)}/s")
        parts.append(f"{len(mgr.items)} total")
        self.statusbar.set_label(" · ".join(parts))
        if self.filter == "active":
            self.listbox.invalidate_filter()

    def update_banners(self):
        self.ffmpeg_banner.set_revealed(ffmpeg_path() is None)
        err = self.app.bridge.error
        self.bridge_banner.set_title(
            f"Browser link unavailable (port in use?): {err}" if err else "")
        self.bridge_banner.set_revealed(bool(err))

    def _filter_func(self, row):
        st = row.item.status
        if self.filter == "active":
            return st != "completed"
        if self.filter == "completed":
            return st == "completed"
        return True

    def _on_filter(self, btn, key):
        if btn.get_active():
            self.filter = key
            self.listbox.invalidate_filter()

    def _on_row_activated(self, _lb, row):
        if row.item.status == "completed":
            self.app.open_file(row.item)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))

    def confirm_remove(self, item):
        dlg = Adw.AlertDialog(heading="Remove download?", body=item.display_name)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("remove", "Remove from List")
        if item.status == "completed":
            dlg.add_response("delete", "Delete File")
            dlg.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        else:
            dlg.set_body(f"{item.display_name}\n\nThe partial download will be deleted.")
            dlg.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("cancel")
        dlg.set_close_response("cancel")

        def on_resp(_d, resp):
            if resp in ("remove", "delete"):
                self.app.manager.remove(item, delete_file=(resp == "delete"))
        dlg.connect("response", on_resp)
        dlg.present(self)
