"""The "Download File Info" / "Download Video" window.

A standalone top-level window (no parent) so it can come to the front even
while RapidGet runs in the background. One window per download; several can
be open at once.
"""

import os
import urllib.parse
import urllib.request

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QPainter, QPainterPath, QPalette, QPixmap, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFileDialog, QFormLayout, QFrame, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
                               QRadioButton, QScrollArea, QSizePolicy, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from .. import checksum, platform
from ..config import ffmpeg_path
from ..engine import DEFAULT_UA, friendly_error, probe
from ..utils import category_for, human_size, human_time, sanitize_filename, unique_path
from . import icons
from .tasks import run_in_thread

ICON_SIZE = 48
THUMB_SIZE = QSize(128, 72)


def _host(url):
    return urllib.parse.urlsplit(url).hostname or url


def _rounded(pixmap, size, radius=6):
    scaled = pixmap.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                           Qt.TransformationMode.SmoothTransformation)
    out = QPixmap(size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, size.width(), size.height()), radius, radius)
    p.setClipPath(clip)
    p.drawPixmap((size.width() - scaled.width()) // 2, (size.height() - scaled.height()) // 2, scaled)
    p.end()
    return out


class _DetailLabel(QLabel):
    """Second column of a quality row; clicking it picks the row."""

    def __init__(self, text, radio):
        super().__init__(text)
        self.radio = radio
        self.setForegroundRole(QPalette.ColorRole.PlaceholderText)

    def mousePressEvent(self, event):
        self.radio.setChecked(True)
        super().mousePressEvent(event)


class DownloadPopup(QDialog):
    """kind: "file", "video" or "auto" (decide from the URL)."""

    def __init__(self, app, url, kind="auto", headers=None, suggested_name=None,
                 direct_src=None, title_hint=None):
        super().__init__(None)
        self.app = app
        self.url = url
        self.kind = kind
        self.headers = headers or {}
        self.suggested_name = suggested_name
        self.direct_src = direct_src if direct_src and direct_src.startswith(("http://", "https://")) else None
        self.title_hint = title_hint
        self.info = None
        self.choices = []
        self.selected = None
        self.folder = None
        self.folder_custom = False
        self.closed = False
        self._from_page = False
        self._raised = False

        self.setWindowTitle("Download File Info")
        self.setWindowIcon(icons.app_icon())
        self.setModal(False)
        self.resize(580, 640 if kind == "video" else 380)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_loading())
        self.stack.addWidget(self._build_error())
        self.stack.addWidget(self._build_form())

        line = QFrame(frameShape=QFrame.Shape.HLine)
        line.setForegroundRole(QPalette.ColorRole.Mid)
        outer.addWidget(line)
        bar = QHBoxLayout()
        bar.setContentsMargins(14, 10, 14, 12)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.clicked.connect(self.reject)
        bar.addWidget(self.cancel_btn)
        bar.addStretch(1)
        self.later_btn = QPushButton("Download Later")
        self.later_btn.setAutoDefault(False)
        self.later_btn.setToolTip("Add to the list without starting it")
        self.later_btn.setEnabled(False)
        self.later_btn.clicked.connect(lambda: self._start(False))
        bar.addWidget(self.later_btn)
        self.start_btn = QPushButton("Start Download")
        self.start_btn.setDefault(True)
        self.start_btn.setProperty("primary", True)
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(lambda: self._start(True))
        bar.addWidget(self.start_btn)
        outer.addLayout(bar)

        QShortcut(QKeySequence("Ctrl+W"), self, activated=self.reject)

        self.stack.setCurrentIndex(0)
        self._load()

    def _build_loading(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.addStretch(1)
        self.spinner = QProgressBar()
        self.spinner.setRange(0, 0)
        self.spinner.setTextVisible(False)
        self.spinner.setFixedWidth(220)
        box.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        self.loading_lbl = QLabel("Getting file information...", alignment=Qt.AlignmentFlag.AlignCenter)
        self.loading_lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        box.addSpacing(6)
        box.addWidget(self.loading_lbl)
        self.loading_host = QLabel(_host(self.url), alignment=Qt.AlignmentFlag.AlignCenter)
        self.loading_host.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        box.addWidget(self.loading_host)
        box.addStretch(1)
        return page

    def _build_error(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(24, 18, 24, 18)
        box.addStretch(1)
        art = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        art.setPixmap(icons.icon("error").pixmap(40, 40))
        box.addWidget(art)
        title = QLabel("Couldn't read this link", alignment=Qt.AlignmentFlag.AlignCenter)
        font = title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        title.setFont(font)
        box.addWidget(title)
        self.error_lbl = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.error_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.error_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error_lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        box.addWidget(self.error_lbl)
        box.addStretch(1)
        return page

    def _build_form(self):
        scroller = QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QFrame.Shape.NoFrame)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        form = QWidget()
        scroller.setWidget(form)
        box = QVBoxLayout(form)
        box.setContentsMargins(16, 14, 16, 12)
        box.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(14)
        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(ICON_SIZE, ICON_SIZE)
        top.addWidget(self.icon_lbl, 0, Qt.AlignmentFlag.AlignTop)
        self.thumb_lbl = QLabel()
        self.thumb_lbl.setFixedSize(THUMB_SIZE)
        self.thumb_lbl.hide()
        top.addWidget(self.thumb_lbl, 0, Qt.AlignmentFlag.AlignTop)
        meta = QVBoxLayout()
        meta.setSpacing(3)
        self.title_lbl = QLabel(wordWrap=True)
        self.title_lbl.setTextFormat(Qt.TextFormat.PlainText)
        font = self.title_lbl.font()
        font.setBold(True)
        self.title_lbl.setFont(font)
        self.title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        meta.addWidget(self.title_lbl)
        self.info_lbl = QLabel(wordWrap=True)
        self.info_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.info_lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        self.info_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        meta.addWidget(self.info_lbl)
        meta.addStretch(1)
        top.addLayout(meta, 1)
        box.addLayout(top)

        fields = QFormLayout()
        fields.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        fields.setHorizontalSpacing(10)
        fields.setVerticalSpacing(8)

        self.url_edit = QLineEdit(self.url, readOnly=True)
        self.url_edit.setCursorPosition(0)
        self.url_edit.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        copy = QToolButton(icon=icons.icon("copy"), toolTip="Copy link", autoRaise=True)
        copy.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.url))
        fields.addRow("URL:", self._with_button(self.url_edit, copy))

        self.name_edit = QLineEdit()
        self.name_label = QLabel("File name:")
        fields.addRow(self.name_label, self.name_edit)

        self.folder_edit = QLineEdit(readOnly=True)
        self.folder_edit.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        pick = QToolButton(icon=icons.icon("folder"), toolTip="Change folder", autoRaise=True)
        pick.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pick.clicked.connect(self._pick_folder)
        fields.addRow("Save to:", self._with_button(self.folder_edit, pick))

        self.sum_edit = QLineEdit(placeholderText="Optional: paste a SHA-256 to check the file when it finishes")
        self.sum_edit.setClearButtonEnabled(True)
        self.sum_edit.setToolTip("MD5, SHA-1, SHA-256 and SHA-512 work too")
        self.sum_hint = QLabel(wordWrap=True)
        self.sum_hint.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        self.sum_hint.hide()
        sum_box = QWidget()
        sum_col = QVBoxLayout(sum_box)
        sum_col.setContentsMargins(0, 0, 0, 0)
        sum_col.setSpacing(3)
        sum_col.addWidget(self.sum_edit)
        sum_col.addWidget(self.sum_hint)
        fields.addRow("Checksum:", sum_box)
        self.fields = fields
        fields.setRowVisible(sum_box, False)
        self.sum_box = sum_box
        box.addLayout(fields)

        self.quality_group = QButtonGroup(self)
        self.video_box = self._choice_box("Video quality")
        self.audio_box = self._choice_box("Audio only")
        self.other_box = self._choice_box("Other")
        for b in (self.video_box, self.audio_box, self.other_box):
            box.addWidget(b)

        self.ff_lbl = QLabel(wordWrap=True)
        self.ff_lbl.setText("Install ffmpeg (sudo apt install ffmpeg) to unlock 720p and higher, and MP3.")
        self.ff_lbl.setStyleSheet(f"color: {icons.ORANGE.name()};")
        self.ff_lbl.hide()
        box.addWidget(self.ff_lbl)
        box.addStretch(1)
        return scroller

    @staticmethod
    def _with_button(edit, button):
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(edit, 1)
        row.addWidget(button)
        return w

    @staticmethod
    def _choice_box(title):
        box = QGroupBox(title)
        grid = QGridLayout(box)
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(4)
        box.hide()
        return box

    def showEvent(self, event):
        super().showEvent(event)
        if not self._raised:
            self._raised = True
            QTimer.singleShot(80, self._raise)

    def _raise(self):
        if not self.closed:
            platform.raise_window(self)

    def done(self, result):
        self.closed = True
        super().done(result)

    def _load(self):
        if self.kind == "video":
            self._load_video()
            return
        url, headers, kind = self.url, self.headers, self.kind

        def work():
            if kind == "auto":
                from ..video import is_video_site
                if is_video_site(url):
                    return ("video", None)
            resp, total, resumable, name, ctype = probe(url, headers)
            resp.close()
            return ("file", (total, resumable, name, ctype))
        run_in_thread(work, self._on_probe)

    def _on_probe(self, res, err):
        if self.closed:
            return
        if err:
            if self.kind == "auto":
                return self._show_error(friendly_error(err))
            # Browser downloads may still work (they can need the browser's cookies): let the user try.
            return self._show_file(None, False, self.suggested_name or os.path.basename(
                urllib.parse.urlsplit(self.url).path) or "download", "", friendly_error(err))
        kind, data = res
        if kind == "video":
            self.kind = "video"
            return self._load_video()
        total, resumable, name, ctype = data
        if ctype.startswith("application/x-bittorrent") or name.lower().endswith(".torrent"):
            self.app.open_torrent_popup(self.url, headers=self.headers)
            return self.reject()
        if self.kind == "auto" and ctype.startswith("text/html"):
            self.kind = "video"       # a web page: look for a video on it
            return self._load_video(from_page=True)
        self._show_file(total, resumable, self.suggested_name or name, ctype, None)

    def _show_file(self, total, resumable, name, ctype, warning):
        self.kind = "file"
        name = sanitize_filename(name, "download")
        cat = category_for(name)
        self.icon_lbl.setPixmap(icons.file_icon(name, cat).pixmap(ICON_SIZE, ICON_SIZE))
        self.title_lbl.setText(name)
        bits = [human_size(total) if total else "Size unknown"]
        if ctype:
            bits.append(ctype.split(";")[0])
        bits.append("Resume supported" if resumable else "No resume")
        if warning:
            bits.append(warning)
        self.info_lbl.setText(" · ".join(bits))
        self.name_edit.setText(name)
        self.name_edit.textChanged.connect(self._on_name_changed)
        self._set_folder(self._category_dir(cat))
        self.fields.setRowVisible(self.sum_box, True)
        if checksum.wants_auto_check(name):
            self._find_checksum(name)
        self._ready()

    def _find_checksum(self, name):
        self._sum_hint("Looking for a published checksum on the server...")
        url, headers = self.url, self.headers

        def done(found, _err):
            if self.closed:
                return
            if found and not self.sum_edit.text().strip():
                digest, source = found
                self.sum_edit.setText(digest)
                self.sum_edit.setCursorPosition(0)
                self._sum_hint(f"Found in {source} on the server. The file is checked when it finishes.")
            elif not self.sum_edit.text().strip():
                self._sum_hint("No checksum found on the server. Paste one from the download page to check "
                               "the file.")
        run_in_thread(lambda: checksum.find_published(url, name, headers), done)

    def _sum_hint(self, text):
        self.sum_hint.setText(text)
        self.sum_hint.setStyleSheet("")
        self.sum_hint.setVisible(bool(text))

    def _load_video(self, from_page=False):
        from ..video import extract_info
        self.setWindowTitle("Download Video")
        if self.height() < 600:
            self.resize(max(self.width(), 580), 640)
        self.loading_lbl.setText("Finding available qualities...")
        self.stack.setCurrentIndex(0)
        self._from_page = from_page
        url, headers = self.url, self.headers
        run_in_thread(lambda: extract_info(url, headers), self._on_info)

    def _on_info(self, info, err):
        from ..video import build_choices, clean_error, pick_thumbnail
        if self.closed:
            return
        if err and not self.direct_src:
            msg = clean_error(err)
            if self._from_page:
                msg = "No downloadable video was found on this page.\n\n" + msg
            return self._show_error(msg)
        self.info = info
        title = (info or {}).get("title") or self.title_hint or "video"
        self.title_lbl.setText(title)
        sub = []
        if info:
            if info.get("uploader") or info.get("channel"):
                sub.append(info.get("uploader") or info.get("channel"))
            if info.get("duration"):
                sub.append(human_time(info["duration"]))
            if info.get("extractor_key") and info["extractor_key"] != "Generic":
                sub.append(info["extractor_key"])
        self.info_lbl.setText(" · ".join(sub))
        self.icon_lbl.setPixmap(icons.icon("Videos").pixmap(ICON_SIZE, ICON_SIZE))
        self.name_label.setText("File name\n(no extension):")
        self.name_edit.setText(sanitize_filename(title, "video"))

        has_ff = ffmpeg_path() is not None
        self.ff_lbl.setVisible(not has_ff)
        self.choices = build_choices(info, has_ff) if info else []
        if self.direct_src:
            self.choices.append(dict(kind="direct", label="Direct video file",
                                     detail="The file this page's player is using",
                                     format=None, ext=None, size=None))
        boxes = {"video": self.video_box, "audio": self.audio_box, "direct": self.other_box}
        # Default: the best quality up to 1080p (4K files are huge).
        default = next((c for c in self.choices if c["kind"] == "video"
                        and c["label"].split("p")[0].isdigit() and int(c["label"].split("p")[0]) <= 1080),
                       self.choices[0] if self.choices else None)
        for ch in self.choices:
            box = boxes[ch["kind"]]
            grid = box.layout()
            row = grid.rowCount()
            radio = QRadioButton(ch["label"])
            detail = _DetailLabel(ch["detail"], radio)
            self.quality_group.addButton(radio)
            radio.toggled.connect(lambda on, c=ch: on and self._on_choice(c))
            grid.addWidget(radio, row, 0)
            grid.addWidget(detail, row, 1)
            box.show()
            if ch is default:
                radio.setChecked(True)
        self._update_video_folder()
        self._ready()
        if info:
            self._load_thumb(pick_thumbnail(info))

    def _ready(self):
        self.stack.setCurrentIndex(2)
        self.start_btn.setEnabled(True)
        self.later_btn.setEnabled(True)
        self.start_btn.setFocus()   # Enter starts; typing meant for another app can't rename the file

    def _show_error(self, msg):
        self.error_lbl.setText(msg[:600])
        self.stack.setCurrentIndex(1)
        self.cancel_btn.setText("Close")
        self.cancel_btn.setDefault(True)

    def _load_thumb(self, url):
        if not url:
            return

        def fetch():
            req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_UA})
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.read(5_000_000)

        def done(data, err):
            if self.closed or err or not data:
                return
            pm = QPixmap()
            if not pm.loadFromData(data):
                return
            dpr = self.devicePixelRatioF()
            target = THUMB_SIZE * dpr
            rounded = _rounded(pm, target, radius=6 * dpr)
            rounded.setDevicePixelRatio(dpr)
            self.thumb_lbl.setPixmap(rounded)
            self.thumb_lbl.show()
            self.icon_lbl.hide()
        run_in_thread(fetch, done)

    def _category_dir(self, cat):
        s = self.app.settings
        return os.path.join(s["download_dir"], cat) if s["categorize"] else s["download_dir"]

    def _set_folder(self, path):
        self.folder = path
        home = os.path.expanduser("~")
        shown = "~" + path[len(home):] if path.startswith(home + os.sep) or path == home else path
        self.folder_edit.setText(shown)
        self.folder_edit.setToolTip(path)
        self.folder_edit.setCursorPosition(0)

    def _on_name_changed(self, text):
        if not self.folder_custom and self.kind == "file":
            self._set_folder(self._category_dir(category_for(text)))

    def _on_choice(self, choice):
        self.selected = choice
        self._update_video_folder()

    def _update_video_folder(self):
        if self.folder_custom or not self.selected:
            return
        cat = "Music" if self.selected["kind"] == "audio" else "Videos"
        self._set_folder(self._category_dir(cat))

    def _pick_folder(self):
        start = self.folder if self.folder and os.path.isdir(self.folder) else self.app.settings["download_dir"]
        path = QFileDialog.getExistingDirectory(self, "Save to folder", start)
        if path:
            self.folder_custom = True
            self._set_folder(path)

    def _start(self, start_now):
        if not self.start_btn.isEnabled():
            return
        mgr = self.app.manager
        folder = self.folder
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            self.info_lbl.setText(f"Can't use that folder: {e.strerror}")
            return
        name = self.name_edit.text().strip()
        if self.kind == "file":
            try:
                digest = checksum.normalize(self.sum_edit.text())
            except ValueError as e:
                self.sum_hint.setText(str(e))
                self.sum_hint.setStyleSheet(f"color: {icons.RED.name()};")
                self.sum_hint.show()
                self.sum_edit.setFocus()
                return
            name = sanitize_filename(name or self.suggested_name or "download", "download")
            path = unique_path(folder, name)
            mgr.add_http(self.url, headers=self.headers, suggested_name=name, from_browser=True,
                         directory=os.path.dirname(path), filename=os.path.basename(path),
                         start=start_now, checksum=digest)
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
            platform.notify("Saved for later",
                            f"{name} is in your RapidGet list. Start it from there when you're ready.",
                            on_click=self.app.present_window, tag="later")
        self.accept()
