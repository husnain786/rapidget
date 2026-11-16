"""The "Download Playlist" window: list a playlist or channel and queue the chosen videos."""

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QProgressBar, QPushButton, QStackedWidget, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import platform
from ..config import ffmpeg_path
from ..utils import human_time, sanitize_filename, unique_path
from . import icons
from .tasks import run_in_thread

HINT, LOADING, ERROR, LIST = range(4)


class PlaylistDialog(QDialog):
    def __init__(self, app, url=""):
        super().__init__(None)
        self.app = app
        self.playlist = None
        self.folder = None
        self.folder_custom = False
        self.closed = False
        self._raised = False
        self._load_id = 0

        self.setWindowTitle("Download Playlist")
        self.setWindowIcon(icons.app_icon())
        self.resize(680, 620)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(16, 14, 16, 8)
        self.url_edit = QLineEdit(url, placeholderText="Paste a playlist or channel link")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.returnPressed.connect(self._load)
        top.addWidget(self.url_edit, 1)
        self.load_btn = QPushButton("Get Videos")
        self.load_btn.setAutoDefault(False)
        self.load_btn.clicked.connect(self._load)
        top.addWidget(self.load_btn)
        outer.addLayout(top)

        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.stack.addWidget(self._centered("Paste a link to a YouTube playlist or channel (or another site "
                                            "yt-dlp supports), then click Get Videos."))
        self.stack.addWidget(self._build_loading())
        self.error_lbl = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.error_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.stack.addWidget(self._centered(None, self.error_lbl, icons.icon("error")))
        self.stack.addWidget(self._build_list())

        line = QFrame(frameShape=QFrame.Shape.HLine)
        line.setForegroundRole(QPalette.ColorRole.Mid)
        outer.addWidget(line)
        bar = QHBoxLayout()
        bar.setContentsMargins(14, 10, 14, 12)
        cancel = QPushButton("Cancel")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        bar.addWidget(cancel)
        bar.addStretch(1)
        self.later_btn = QPushButton("Download Later")
        self.later_btn.setAutoDefault(False)
        self.later_btn.setToolTip("Add the videos to the queue without starting them")
        self.later_btn.clicked.connect(lambda: self._start(False))
        bar.addWidget(self.later_btn)
        self.start_btn = QPushButton("Start Download")
        self.start_btn.setProperty("primary", True)
        self.start_btn.setAutoDefault(False)
        self.start_btn.clicked.connect(lambda: self._start(True))
        bar.addWidget(self.start_btn)
        outer.addLayout(bar)
        self._set_ready(False)

        QShortcut(QKeySequence("Ctrl+W"), self, activated=self.reject)
        if url:
            QTimer.singleShot(0, self._load)

    @staticmethod
    def _centered(text, label=None, icon=None):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(32, 18, 32, 18)
        box.addStretch(1)
        if icon:
            art = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            art.setPixmap(icon.pixmap(40, 40))
            box.addWidget(art)
        label = label or QLabel(text, alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        box.addWidget(label)
        box.addStretch(1)
        return page

    def _build_loading(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.addStretch(1)
        spinner = QProgressBar()
        spinner.setRange(0, 0)
        spinner.setTextVisible(False)
        spinner.setFixedWidth(220)
        box.addWidget(spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        lbl = QLabel("Getting the list of videos...", alignment=Qt.AlignmentFlag.AlignCenter)
        lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        box.addWidget(lbl)
        box.addStretch(1)
        return page

    def _build_list(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(16, 6, 16, 10)
        box.setSpacing(10)
        self.title_lbl = QLabel(wordWrap=True)
        self.title_lbl.setTextFormat(Qt.TextFormat.PlainText)
        font = self.title_lbl.font()
        font.setBold(True)
        self.title_lbl.setFont(font)
        box.addWidget(self.title_lbl)
        self.info_lbl = QLabel()
        self.info_lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        box.addWidget(self.info_lbl)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["#", "Title", "Length"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(lambda *_: self._update_summary())
        box.addWidget(self.tree, 1)

        row = QHBoxLayout()
        for text, state in (("Select All", Qt.CheckState.Checked), ("Select None", Qt.CheckState.Unchecked)):
            btn = QPushButton(text)
            btn.setAutoDefault(False)
            btn.clicked.connect(lambda _=False, st=state: self._check_all(st))
            row.addWidget(btn)
        row.addStretch(1)
        self.summary_lbl = QLabel()
        self.summary_lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        row.addWidget(self.summary_lbl)
        box.addLayout(row)

        from ..video import PLAYLIST_QUALITIES
        fields = QFormLayout()
        fields.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.quality = QComboBox()
        has_ff = ffmpeg_path() is not None
        for i, q in enumerate(PLAYLIST_QUALITIES):
            self.quality.addItem(q[0] + ("" if has_ff or not q[5] else " (needs ffmpeg)"), i)
            if q[5] and not has_ff:
                self.quality.model().item(i).setEnabled(False)
        self.quality.setCurrentIndex(0 if has_ff else 3)
        self.quality.currentIndexChanged.connect(lambda *_: self._update_folder())
        fields.addRow("Quality:", self.quality)
        self.folder_edit = QLineEdit(readOnly=True)
        self.folder_edit.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        pick = QToolButton(icon=icons.icon("folder"), toolTip="Change folder", autoRaise=True)
        pick.clicked.connect(self._pick_folder)
        w = QWidget()
        r = QHBoxLayout(w)
        r.setContentsMargins(0, 0, 0, 0)
        r.addWidget(self.folder_edit, 1)
        r.addWidget(pick)
        fields.addRow("Save to:", w)
        box.addLayout(fields)
        return page

    def showEvent(self, event):
        super().showEvent(event)
        if not self._raised:
            self._raised = True
            QTimer.singleShot(80, lambda: not self.closed and platform.raise_window(self))

    def done(self, result):
        self.closed = True
        super().done(result)

    def _set_ready(self, ready):
        self.start_btn.setEnabled(ready)
        self.later_btn.setEnabled(ready)
        self.start_btn.setDefault(ready)
        self.load_btn.setDefault(not ready)

    def _load(self):
        url = self.url_edit.text().strip()
        if not url.startswith(("http://", "https://")):
            self.error_lbl.setText("Please enter a link starting with http:// or https://")
            self.stack.setCurrentIndex(ERROR)
            return
        self._load_id += 1
        load_id = self._load_id
        self._set_ready(False)
        self.stack.setCurrentIndex(LOADING)

        def work():
            from ..video import extract_playlist
            return extract_playlist(url)

        def done(res, err):
            if self.closed or load_id != self._load_id:
                return
            if err:
                from ..video import clean_error
                self.error_lbl.setText(clean_error(err))
                self.stack.setCurrentIndex(ERROR)
                return
            self._show(res)
        run_in_thread(work, done)

    def _show(self, playlist):
        self.playlist = playlist
        videos = playlist["videos"]
        self.title_lbl.setText(playlist["title"])
        info = [f"{len(videos)} video{'s' if len(videos) != 1 else ''}"]
        if playlist.get("uploader"):
            info.append(playlist["uploader"])
        self.info_lbl.setText(" · ".join(info))
        self.tree.blockSignals(True)
        self.tree.clear()
        for n, v in enumerate(videos, 1):
            node = QTreeWidgetItem([str(n), v["title"], human_time(v["duration"]) if v.get("duration") else ""])
            node.setFlags(node.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            node.setCheckState(0, Qt.CheckState.Checked)
            node.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            node.setToolTip(1, v["url"])
            self.tree.addTopLevelItem(node)
        self.tree.blockSignals(False)
        self.folder_custom = False
        self._update_folder()
        self._update_summary()
        self.stack.setCurrentIndex(LIST)
        self.start_btn.setFocus()

    def _checked(self):
        return [i for i in range(self.tree.topLevelItemCount())
                if self.tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked]

    def _check_all(self, state):
        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setCheckState(0, state)
        self.tree.blockSignals(False)
        self._update_summary()

    def _update_summary(self):
        picked = len(self._checked())
        self.summary_lbl.setText(f"{picked} of {self.tree.topLevelItemCount()} selected")
        self._set_ready(picked > 0)

    def _choice(self):
        from ..video import playlist_choice
        return playlist_choice(self.quality.currentData())

    def _update_folder(self):
        if self.folder_custom or not self.playlist:
            return
        s = self.app.settings
        cat = "Music" if self._choice()["kind"] == "audio" else "Videos"
        base = os.path.join(s["download_dir"], cat) if s["categorize"] else s["download_dir"]
        self._set_folder(os.path.join(base, sanitize_filename(self.playlist["title"], "Playlist")))

    def _set_folder(self, path):
        self.folder = path
        home = os.path.expanduser("~")
        shown = "~" + path[len(home):] if path.startswith(home + os.sep) else path
        self.folder_edit.setText(shown)
        self.folder_edit.setToolTip(path)
        self.folder_edit.setCursorPosition(0)

    def _pick_folder(self):
        start = self.folder if self.folder and os.path.isdir(self.folder) else self.app.settings["download_dir"]
        path = QFileDialog.getExistingDirectory(self, "Save to folder", start)
        if path:
            self.folder_custom = True
            self._set_folder(path)

    def _start(self, start_now):
        picked = self._checked()
        if not picked or not self.playlist:
            return
        try:
            os.makedirs(self.folder, exist_ok=True)
        except OSError as e:
            self.info_lbl.setText(f"Can't use that folder: {e.strerror}")
            return
        choice = self._choice()
        category = "Music" if choice["kind"] == "audio" else "Videos"
        videos = self.playlist["videos"]
        width = max(2, len(str(len(videos))))
        for i in picked:
            v = videos[i]
            name = f"{i + 1:0{width}d} - {sanitize_filename(v['title'], 'video')}.{choice['ext']}"
            path = unique_path(self.folder, name)
            self.app.manager.add_video(v["url"], choice, v["title"], self.folder, os.path.basename(path),
                                       category, start=start_now)
        if not start_now:
            platform.notify("Added to the queue", f"{len(picked)} videos from {self.playlist['title']}. "
                            "Start them with Start Queue or the scheduler.", on_click=self.app.present_window,
                            tag="later")
        self.accept()
