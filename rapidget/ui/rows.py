"""One row in the download list."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Pango  # noqa: E402

from ..utils import CATEGORY_ICONS, category_for, human_size, human_time  # noqa: E402

STATUS_TEXT = {
    "queued": "Waiting in queue",
    "probing": "Connecting…",
    "merging": "Merging video and audio…",
    "paused": "Paused",
}


class DownloadRow(Gtk.ListBoxRow):
    def __init__(self, item, window):
        super().__init__()
        self.item = item
        self.window = window
        self.add_css_class("download-row")

        box = Gtk.Box(spacing=12, margin_top=10, margin_bottom=10, margin_start=12, margin_end=8)
        self.set_child(box)

        self.icon = Gtk.Image(pixel_size=32, valign=Gtk.Align.CENTER)
        self.icon.add_css_class("dim-label")
        box.append(self.icon)

        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, hexpand=True,
                      valign=Gtk.Align.CENTER)
        box.append(mid)
        self.name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.name.add_css_class("heading")
        mid.append(self.name)
        self.progress = Gtk.ProgressBar()
        mid.append(self.progress)
        self.status = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.status.add_css_class("caption")
        self.status.add_css_class("dim-label")
        mid.append(self.status)

        self.toggle_btn = Gtk.Button(valign=Gtk.Align.CENTER)
        self.toggle_btn.add_css_class("flat")
        self.toggle_btn.add_css_class("circular")
        self.toggle_btn.connect("clicked", self._on_toggle)
        box.append(self.toggle_btn)

        self.open_btn = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER,
                                   tooltip_text="Show in folder")
        self.open_btn.add_css_class("flat")
        self.open_btn.add_css_class("circular")
        self.open_btn.connect("clicked", lambda *_: window.app.show_in_folder(self.item))
        box.append(self.open_btn)

        self.remove_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                     tooltip_text="Remove")
        self.remove_btn.add_css_class("flat")
        self.remove_btn.add_css_class("circular")
        self.remove_btn.connect("clicked", lambda *_: window.confirm_remove(self.item))
        box.append(self.remove_btn)

        self._pulse = False
        self.update()

    def _on_toggle(self, *_):
        it = self.item
        mgr = self.window.app.manager
        if it.status == "completed":
            self.window.app.open_file(it)
        elif it.is_active or it.status == "queued":
            mgr.pause(it)
        else:
            mgr.resume(it)
        self.update()

    def update(self):
        it = self.item
        self.name.set_label(it.display_name)
        self.name.set_tooltip_text(it.path or it.url)
        cat = it.category or (category_for(it.filename) if it.filename else "Other")
        if it.kind == "video" and not it.category:
            cat = "Videos"
        self.icon.set_from_icon_name(CATEGORY_ICONS.get(cat, CATEGORY_ICONS["Other"]))

        frac = it.fraction
        st = it.status
        if st == "completed":
            self.progress.set_visible(False)
            done = human_size(it.total or it.downloaded)
            self.status.set_label(f"Completed · {done}")
        else:
            self.progress.set_visible(True)
            if frac is None and st in ("downloading", "probing"):
                self.progress.pulse()
            else:
                self.progress.set_fraction(frac or 0.0)

        if st == "downloading":
            size = f"{human_size(it.downloaded)} of {human_size(it.total)}" if it.total \
                else human_size(it.downloaded)
            pct = f"{frac * 100:.0f}% · " if frac is not None else ""
            self.status.set_label(f"{pct}{size} · {human_size(it.speed)}/s · {human_time(it.eta)} left")
        elif st == "failed":
            self.status.set_label(f"Failed: {it.error or 'unknown error'}")
        elif st == "paused" and it.total:
            self.status.set_label(f"Paused · {human_size(it.downloaded)} of {human_size(it.total)}")
        elif st in STATUS_TEXT:
            self.status.set_label(STATUS_TEXT[st])

        if st == "failed":
            self.status.add_css_class("error")
        else:
            self.status.remove_css_class("error")

        if st == "completed":
            self.toggle_btn.set_icon_name("document-open-symbolic")
            self.toggle_btn.set_tooltip_text("Open file")
        elif it.is_active or st == "queued":
            self.toggle_btn.set_icon_name("media-playback-pause-symbolic")
            self.toggle_btn.set_tooltip_text("Pause")
        elif st == "failed":
            self.toggle_btn.set_icon_name("view-refresh-symbolic")
            self.toggle_btn.set_tooltip_text("Retry")
        else:
            self.toggle_btn.set_icon_name("media-playback-start-symbolic")
            self.toggle_btn.set_tooltip_text("Resume")
        self.toggle_btn.set_sensitive(st != "merging")
