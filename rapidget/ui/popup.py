"""IDM-style "Download File Info" window.

A standalone window (not attached to the main window) so GNOME brings it to
the front even while RapidGet is running in the background. One window per
download; several can be open at once.
"""

import os
import urllib.parse
import urllib.request

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from ..config import ffmpeg_path  # noqa: E402
from ..engine import DEFAULT_UA, friendly_error, probe  # noqa: E402
from ..utils import (CATEGORY_ICONS, category_for, human_size, human_time,  # noqa: E402
                     sanitize_filename, unique_path)
from .dialogs import run_in_thread  # noqa: E402


def _host(url):
    return urllib.parse.urlsplit(url).hostname or url


class DownloadPopup(Adw.Window):
    """kind: "file", "video" or "auto" (decide from the URL)."""

    def __init__(self, app, url, kind="auto", headers=None, suggested_name=None,
                 direct_src=None, title_hint=None):
        super().__init__(application=app, title="Download File Info",
                         default_width=580 if kind == "video" else 560,
                         default_height=660 if kind == "video" else 440)
        self.app = app
        self.url = url
        self.kind = kind
        self.headers = headers or {}
        self.suggested_name = suggested_name
        self.direct_src = direct_src if direct_src and direct_src.startswith(("http://", "https://")) else None
        self.title_hint = title_hint
        self.info = None          # yt-dlp info (video)
        self.choices = []
        self.selected = None
        self.folder = None
        self.folder_custom = False

        tv = Adw.ToolbarView()
        self.wtitle = Adw.WindowTitle(title="Download File Info", subtitle=_host(url))
        header = Adw.HeaderBar(title_widget=self.wtitle)
        tv.add_top_bar(header)
        self.set_content(tv)

        # ---- body
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        tv.set_content(self.stack)

        loading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                          valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, margin_top=24, margin_bottom=24)
        loading.append(Adw.Spinner(width_request=36, height_request=36))
        self.loading_lbl = Gtk.Label(label="Getting file information…")
        self.loading_lbl.add_css_class("dim-label")
        loading.append(self.loading_lbl)
        self.stack.add_named(loading, "loading")

        self.error_page = Adw.StatusPage(icon_name="dialog-error-symbolic", title="Couldn't read this link")
        self.error_page.add_css_class("compact")
        self.stack.add_named(self.error_page, "error")

        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                       margin_top=6, margin_bottom=12, margin_start=16, margin_end=16)
        scroller.set_child(form)
        self.stack.add_named(scroller, "form")

        top = Gtk.Box(spacing=14)
        self.icon = Gtk.Image(pixel_size=48, icon_name="folder-download-symbolic")
        self.icon.add_css_class("dim-label")
        top.append(self.icon)
        self.thumb = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, width_request=128,
                                 height_request=72, visible=False)
        self.thumb.add_css_class("card")
        self.thumb.set_overflow(Gtk.Overflow.HIDDEN)
        top.append(self.thumb)
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER, hexpand=True)
        self.title_lbl = Gtk.Label(xalign=0, wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END)
        self.title_lbl.add_css_class("heading")
        self.info_lbl = Gtk.Label(xalign=0, wrap=True)
        self.info_lbl.add_css_class("dim-label")
        self.info_lbl.add_css_class("caption")
        meta.append(self.title_lbl)
        meta.append(self.info_lbl)
        top.append(meta)
        form.append(top)

        g = Adw.PreferencesGroup()
        self.url_row = Adw.ActionRow(title="URL", subtitle=GLib.markup_escape_text(url),
                                     subtitle_lines=1)
        self.url_row.add_css_class("property")
        copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Copy link")
        copy.add_css_class("flat")
        copy.connect("clicked", lambda *_: Gdk.Display.get_default().get_clipboard().set(self.url))
        self.url_row.add_suffix(copy)
        g.add(self.url_row)
        self.name_row = Adw.EntryRow(title="File name")
        self.name_row.connect("entry-activated", lambda *_: self._start(True))
        g.add(self.name_row)
        self.folder_row = Adw.ActionRow(title="Save to", subtitle_lines=1)
        self.folder_row.add_css_class("property")
        pick = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Change folder")
        pick.add_css_class("flat")
        pick.connect("clicked", self._pick_folder)
        self.folder_row.add_suffix(pick)
        self.folder_row.set_activatable_widget(pick)
        g.add(self.folder_row)
        form.append(g)

        self.video_group = Adw.PreferencesGroup(title="Video quality", visible=False)
        self.audio_group = Adw.PreferencesGroup(title="Audio only", visible=False)
        self.other_group = Adw.PreferencesGroup(title="Other", visible=False)
        form.append(self.video_group)
        form.append(self.audio_group)
        form.append(self.other_group)
        self.ff_lbl = Gtk.Label(wrap=True, xalign=0, visible=False, label=(
            "Install ffmpeg (sudo apt install ffmpeg) to unlock 720p and higher, and MP3."))
        self.ff_lbl.add_css_class("caption")
        self.ff_lbl.add_css_class("warning")
        form.append(self.ff_lbl)

        # ---- buttons
        bar = Gtk.Box(spacing=8, margin_top=10, margin_bottom=10, margin_start=12, margin_end=12)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.close())
        bar.append(cancel)
        bar.append(Gtk.Box(hexpand=True))
        self.later_btn = Gtk.Button(label="Download Later", sensitive=False,
                                    tooltip_text="Add to the list without starting it")
        self.later_btn.connect("clicked", lambda *_: self._start(False))
        bar.append(self.later_btn)
        self.start_btn = Gtk.Button(label="Start Download", sensitive=False)
        self.start_btn.add_css_class("suggested-action")
        self.start_btn.connect("clicked", lambda *_: self._start(True))
        bar.append(self.start_btn)
        tv.add_bottom_bar(bar)
        self.set_default_widget(self.start_btn)

        esc = Gtk.ShortcutController()
        esc.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("Escape"),
                                          Gtk.CallbackAction.new(lambda *_: (self.close(), True)[1])))
        self.add_controller(esc)

        self.connect("map", lambda *_: GLib.timeout_add(80, self._raise))
        self.stack.set_visible_child_name("loading")
        self._load()

    def _raise(self):
        from .xraise import bring_to_front
        bring_to_front(self)
        return False
    def _load(self):
        if self.kind == "video":
            self._load_video()
            return
        url, headers = self.url, self.headers

        def work():
            if self.kind == "auto":
                from ..video import is_video_site
                if is_video_site(url):
                    return ("video", None)
            resp, total, resumable, name, ctype = probe(url, headers)
            resp.close()
            return ("file", (total, resumable, name, ctype))
        run_in_thread(work, self._on_probe)

    def _on_probe(self, res, err):
        if err:
            if self.kind == "auto":
                return self._show_error(friendly_error(err))
            # browser downloads may still work (e.g. need its cookies): let the user try
            return self._show_file(None, False, self.suggested_name or os.path.basename(
                urllib.parse.urlsplit(self.url).path) or "download", "", friendly_error(err))
        kind, data = res
        if kind == "video":
            self.kind = "video"
            return self._load_video()
        total, resumable, name, ctype = data
        if self.kind == "auto" and ctype.startswith("text/html"):
            self.kind = "video"       # a web page: look for a video on it
            return self._load_video(from_page=True)
        self._show_file(total, resumable, self.suggested_name or name, ctype, None)

    def _show_file(self, total, resumable, name, ctype, warning):
        self.kind = "file"
        name = sanitize_filename(name, "download")
        cat = category_for(name)
        self.icon.set_from_icon_name(CATEGORY_ICONS.get(cat, "text-x-generic-symbolic"))
        self.title_lbl.set_label(name)
        bits = [human_size(total) if total else "Size unknown"]
        if ctype:
            bits.append(ctype.split(";")[0])
        bits.append("Resume supported" if resumable else "No resume")
        if warning:
            bits.append(warning)
        self.info_lbl.set_label(" · ".join(bits))
        self.name_row.set_text(name)
        self.name_row.connect("changed", self._on_name_changed)
        self._set_folder(self._category_dir(cat))
        self._ready()

    def _load_video(self, from_page=False):
        from ..video import extract_info
        self.set_default_size(580, 660)
        self.set_title("Download Video")
        self.wtitle.set_title("Download Video")
        self.loading_lbl.set_label("Finding available qualities…")
        self.stack.set_visible_child_name("loading")
        self._from_page = from_page
        run_in_thread(lambda: extract_info(self.url, self.headers), self._on_info)

    def _on_info(self, info, err):
        from ..video import build_choices, clean_error, pick_thumbnail
        if err and not self.direct_src:
            msg = clean_error(err)
            if getattr(self, "_from_page", False):
                msg = "No downloadable video was found on this page.\n\n" + msg
            return self._show_error(msg)
        self.info = info
        title = (info or {}).get("title") or self.title_hint or "video"
        self.title_lbl.set_label(title)
        sub = []
        if info:
            if info.get("uploader") or info.get("channel"):
                sub.append(info.get("uploader") or info.get("channel"))
            if info.get("duration"):
                sub.append(human_time(info["duration"]))
            if info.get("extractor_key") and info["extractor_key"] != "Generic":
                sub.append(info["extractor_key"])
        self.info_lbl.set_label(" · ".join(sub))
        self.icon.set_from_icon_name("video-x-generic-symbolic")
        self.name_row.set_title("File name (without extension)")
        self.name_row.set_text(sanitize_filename(title, "video"))

        has_ff = ffmpeg_path() is not None
        self.ff_lbl.set_visible(not has_ff)
        self.choices = build_choices(info, has_ff) if info else []
        if self.direct_src:
            self.choices.append(dict(kind="direct", label="Direct video file",
                                     detail="The file this page's player is using",
                                     format=None, ext=None, size=None))
        groups = {"video": self.video_group, "audio": self.audio_group, "direct": self.other_group}
        # default: the best quality up to 1080p (4K files are huge)
        default = next((c for c in self.choices if c["kind"] == "video"
                        and c["label"].split("p")[0].isdigit() and int(c["label"].split("p")[0]) <= 1080),
                       self.choices[0] if self.choices else None)
        first = None
        for ch in self.choices:
            row = Adw.ActionRow(title=ch["label"], subtitle=ch["detail"])
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if first:
                check.set_group(first)
            else:
                first = check
            if ch is default:
                check.set_active(True)
                self.selected = ch
            check.connect("toggled", self._on_toggle, ch)
            row.add_prefix(check)
            row.set_activatable_widget(check)
            groups[ch["kind"]].add(row)
            groups[ch["kind"]].set_visible(True)
        self._update_video_folder()
        self._ready()
        if info:
            self._load_thumb(pick_thumbnail(info))

    def _ready(self):
        self.stack.set_visible_child_name("form")
        self.start_btn.set_sensitive(True)
        self.later_btn.set_sensitive(True)
        self.start_btn.grab_focus()      # Enter = start; typing elsewhere won't rename the file

    def _show_error(self, msg):
        self.error_page.set_description(GLib.markup_escape_text(msg[:600]))
        self.stack.set_visible_child_name("error")

    def _load_thumb(self, url):
        if not url:
            return

        def fetch():
            req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_UA})
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.read(5_000_000)

        def done(data, err):
            if err or not data:
                return
            try:
                tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
            except GLib.Error:
                return
            self.thumb.set_paintable(tex)
            self.thumb.set_visible(True)
            self.icon.set_visible(False)
        run_in_thread(fetch, done)
    def _category_dir(self, cat):
        s = self.app.settings
        return os.path.join(s["download_dir"], cat) if s["categorize"] else s["download_dir"]

    def _set_folder(self, path):
        self.folder = path
        home = os.path.expanduser("~")
        shown = "~" + path[len(home):] if path.startswith(home) else path
        self.folder_row.set_subtitle(GLib.markup_escape_text(shown))

    def _on_name_changed(self, *_):
        if not self.folder_custom and self.kind == "file":
            self._set_folder(self._category_dir(category_for(self.name_row.get_text())))

    def _on_toggle(self, btn, choice):
        if btn.get_active():
            self.selected = choice
            self._update_video_folder()

    def _update_video_folder(self):
        if self.folder_custom or not self.selected:
            return
        cat = "Music" if self.selected["kind"] == "audio" else "Videos"
        self._set_folder(self._category_dir(cat))

    def _pick_folder(self, *_):
        dlg = Gtk.FileDialog(title="Save to folder")
        if self.folder and os.path.isdir(self.folder):
            dlg.set_initial_folder(Gio.File.new_for_path(self.folder))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self.folder_custom = True
                self._set_folder(f.get_path())
        dlg.select_folder(self, None, done)
    def _start(self, start_now):
        if not self.start_btn.get_sensitive():
            return
        mgr = self.app.manager
        folder = self.folder
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            self.info_lbl.set_label(f"Can't use that folder: {e.strerror}")
            return
        name = self.name_row.get_text().strip()
        if self.kind == "file":
            name = sanitize_filename(name or self.suggested_name or "download", "download")
            path = unique_path(folder, name)
            mgr.add_http(self.url, headers=self.headers, suggested_name=name, from_browser=True,
                         directory=os.path.dirname(path), filename=os.path.basename(path),
                         start=start_now)
        else:
            ch = self.selected
            if not ch:
                return
            if ch["kind"] == "direct":
                fname = sanitize_filename(name or "video", "video") + ".mp4"
                path = unique_path(folder, fname)
                mgr.add_http(self.direct_src, headers=self.headers, from_browser=True,
                             directory=os.path.dirname(path), filename=os.path.basename(path),
                             start=start_now)
            else:
                fname = sanitize_filename(name or (self.info or {}).get("title") or "video", "video")
                path = unique_path(folder, fname + "." + ch["ext"])
                page = (self.info or {}).get("webpage_url") or self.url
                mgr.add_video(page, ch, (self.info or {}).get("title"), os.path.dirname(path),
                              os.path.basename(path), "Music" if ch["kind"] == "audio" else "Videos",
                              headers=self.headers, start=start_now)
        if not start_now:
            n = Gio.Notification.new("Saved for later")
            n.set_body(f"{name} is in your RapidGet list. Start it from there when you're ready.")
            n.set_default_action("app.show")
            self.app.send_notification("later", n)
        self.close()
