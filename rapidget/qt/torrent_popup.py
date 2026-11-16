"""The "Download Torrent" window: shows a torrent's files and lets the user pick which to get."""

import os
import re
import shutil
import urllib.request

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QProgressBar, QPushButton, QStackedWidget, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import platform, torrent
from ..engine import DEFAULT_UA, friendly_error
from ..utils import category_for, human_size
from . import icons
from .tasks import run_in_thread

ICON_SIZE = 48
MAX_TORRENT_FILE = 20 * 1024 * 1024
FILE_ROLE = Qt.ItemDataRole.UserRole


def _fetch_torrent_url(url, headers):
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read(MAX_TORRENT_FILE + 1)
    if len(data) > MAX_TORRENT_FILE:
        raise torrent.TorrentError("This file is too big to be a .torrent file")
    return data


class TorrentPopup(QDialog):
    def __init__(self, app, source, headers=None):
        super().__init__(None)
        self.app = app
        self.source = source
        self.headers = headers or {}
        self.meta = None
        self.folder = None
        self.closed = False
        self._raised = False
        self._file_items = []

        self.setWindowTitle("Download Torrent")
        self.setWindowIcon(icons.app_icon())
        self.setModal(False)
        self.resize(620, 560)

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
        self._load()

    def _build_loading(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.addStretch(1)
        spinner = QProgressBar()
        spinner.setRange(0, 0)
        spinner.setTextVisible(False)
        spinner.setFixedWidth(220)
        box.addWidget(spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        box.addSpacing(6)
        magnet = torrent.is_magnet(self.source)
        text = "Getting the file list from peers..." if magnet else "Reading the torrent..."
        for line in (text, "This can take a minute" if magnet else ""):
            lbl = QLabel(line, alignment=Qt.AlignmentFlag.AlignCenter)
            lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
            box.addWidget(lbl)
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
        self.error_title = QLabel("Couldn't open this torrent", alignment=Qt.AlignmentFlag.AlignCenter)
        font = self.error_title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        self.error_title.setFont(font)
        box.addWidget(self.error_title)
        self.error_lbl = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.error_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.error_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error_lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        box.addWidget(self.error_lbl)
        box.addStretch(1)
        return page

    def _build_form(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(16, 14, 16, 12)
        box.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(14)
        icon = QLabel()
        icon.setPixmap(icons.icon("Torrents").pixmap(ICON_SIZE, ICON_SIZE))
        icon.setFixedSize(ICON_SIZE, ICON_SIZE)
        top.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        meta = QVBoxLayout()
        meta.setSpacing(3)
        self.title_lbl = QLabel(wordWrap=True)
        self.title_lbl.setTextFormat(Qt.TextFormat.PlainText)
        font = self.title_lbl.font()
        font.setBold(True)
        self.title_lbl.setFont(font)
        meta.addWidget(self.title_lbl)
        self.info_lbl = QLabel(wordWrap=True)
        self.info_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.info_lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        meta.addWidget(self.info_lbl)
        meta.addStretch(1)
        top.addLayout(meta, 1)
        box.addLayout(top)

        fields = QFormLayout()
        fields.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        fields.setHorizontalSpacing(10)
        fields.setVerticalSpacing(8)
        source = QLineEdit(self.source, readOnly=True)
        source.setCursorPosition(0)
        source.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        copy = QToolButton(icon=icons.icon("copy"), toolTip="Copy", autoRaise=True)
        copy.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.source))
        fields.addRow("Link:" if not os.path.isabs(self.source) else "File:", self._with_button(source, copy))
        self.folder_edit = QLineEdit(readOnly=True)
        self.folder_edit.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        pick = QToolButton(icon=icons.icon("folder"), toolTip="Change folder", autoRaise=True)
        pick.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pick.clicked.connect(self._pick_folder)
        fields.addRow("Save to:", self._with_button(self.folder_edit, pick))
        box.addLayout(fields)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Name", "Size"])
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(lambda *_: self._update_summary())
        box.addWidget(self.tree, 1)

        self.summary_lbl = QLabel()
        box.addWidget(self.summary_lbl)
        return page

    @staticmethod
    def _with_button(edit, button):
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(edit, 1)
        row.addWidget(button)
        return w

    def showEvent(self, event):
        super().showEvent(event)
        if not self._raised:
            self._raised = True
            QTimer.singleShot(80, lambda: not self.closed and platform.raise_window(self))

    def done(self, result):
        self.closed = True
        super().done(result)

    def _load(self):
        if not torrent.available():
            return self._show_error(torrent.INSTALL_HINT, "Torrent support is not installed")
        source, headers, mgr = self.source, self.headers, self.app.manager
        if torrent.is_magnet(source):
            ih = torrent.magnet_hash(source)
            if ih and mgr.find_torrent(ih):
                return self._show_duplicate()
            session = mgr.torrents

            def work():
                return session.fetch_meta(source, lambda: self.closed)
        elif source.startswith(("http://", "https://")):
            def work():
                return torrent.meta_from_bytes(_fetch_torrent_url(source, headers))
        else:
            def work():
                with open(source, "rb") as f:
                    return torrent.meta_from_bytes(f.read(MAX_TORRENT_FILE))
        run_in_thread(work, self._on_meta)

    def _on_meta(self, meta, err):
        if self.closed:
            return
        if err:
            msg = str(err) if isinstance(err, torrent.TorrentError) else friendly_error(err)
            return self._show_error(msg)
        if self.app.manager.find_torrent(meta.info_hash):
            return self._show_duplicate()
        self.meta = meta
        self.title_lbl.setText(meta.name)
        count = len(meta.files) - len(meta.pads)
        self.info_lbl.setText(f"{human_size(meta.total)} · {count} file{'s' if count != 1 else ''}")
        self._fill_tree(meta.files)
        s = self.app.settings
        self._set_folder(os.path.join(s["download_dir"], "Torrents") if s["categorize"] else s["download_dir"])
        self.stack.setCurrentIndex(2)
        self.start_btn.setEnabled(True)
        self.later_btn.setEnabled(True)
        self.start_btn.setFocus()

    def _fill_tree(self, files):
        self.tree.blockSignals(True)
        folders = {}
        for index, (path, size) in enumerate(files):
            if index in self.meta.pads:
                continue
            parts = [p for p in re.split(r"[\\/]", path) if p]
            parent = None
            for depth in range(len(parts) - 1):
                key = tuple(parts[:depth + 1])
                node = folders.get(key)
                if node is None:
                    node = QTreeWidgetItem([parts[depth], ""])
                    node.setIcon(0, icons.icon("folder"))
                    node.setFlags(node.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                    node.setCheckState(0, Qt.CheckState.Checked)
                    node.setData(1, FILE_ROLE, 0)
                    (parent.addChild(node) if parent else self.tree.addTopLevelItem(node))
                    folders[key] = node
                node.setData(1, FILE_ROLE, node.data(1, FILE_ROLE) + size)
                parent = node
            leaf = QTreeWidgetItem([parts[-1] if parts else path, human_size(size)])
            leaf.setIcon(0, icons.file_icon(leaf.text(0), category_for(leaf.text(0))))
            leaf.setFlags(leaf.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            leaf.setCheckState(0, Qt.CheckState.Checked)
            leaf.setData(0, FILE_ROLE, index)
            leaf.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            (parent.addChild(leaf) if parent else self.tree.addTopLevelItem(leaf))
            self._file_items.append(leaf)
        for node in folders.values():
            node.setText(1, human_size(node.data(1, FILE_ROLE)))
            node.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.tree.expandAll()
        self.tree.setRootIsDecorated(bool(folders))
        self.tree.blockSignals(False)
        self._update_summary()

    def _priorities(self):
        prio = [0] * len(self.meta.files)
        for leaf in self._file_items:
            if leaf.checkState(0) == Qt.CheckState.Checked:
                prio[leaf.data(0, FILE_ROLE)] = 4
        return prio

    def _update_summary(self):
        if not self.meta:
            return
        prio = self._priorities()
        picked = sum(1 for p in prio if p)
        size = sum(f[1] for f, p in zip(self.meta.files, prio) if p)
        text = f"Selected {picked} of {len(self._file_items)} files, {human_size(size)}"
        warn = False
        if self.folder:
            probe = self.folder
            while probe and not os.path.isdir(probe):
                probe = os.path.dirname(probe)
            try:
                free = shutil.disk_usage(probe).free
                text += f" · {human_size(free)} free"
                warn = size > free
            except OSError:
                pass
        if warn:
            text += " · Not enough free space"
        self.summary_lbl.setText(text)
        self.summary_lbl.setStyleSheet(f"color: {icons.RED.name()};" if warn else "")
        self.summary_lbl.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        self.start_btn.setEnabled(picked > 0)
        self.later_btn.setEnabled(picked > 0)

    def _show_error(self, msg, title=None):
        if title:
            self.error_title.setText(title)
        self.error_lbl.setText(msg[:600])
        self.stack.setCurrentIndex(1)
        self.cancel_btn.setText("Close")
        self.cancel_btn.setDefault(True)

    def _show_duplicate(self):
        self._show_error("You can find it in the Torrents category of the main window.",
                         "This torrent is already in your list")

    def _set_folder(self, path):
        self.folder = path
        home = os.path.expanduser("~")
        shown = "~" + path[len(home):] if path.startswith(home + os.sep) or path == home else path
        self.folder_edit.setText(shown)
        self.folder_edit.setToolTip(path)
        self.folder_edit.setCursorPosition(0)
        self._update_summary()

    def _pick_folder(self):
        start = self.folder if self.folder and os.path.isdir(self.folder) else self.app.settings["download_dir"]
        path = QFileDialog.getExistingDirectory(self, "Save to folder", start)
        if path:
            self._set_folder(path)

    def _start(self, start_now):
        if not self.start_btn.isEnabled() or not self.meta:
            return
        try:
            os.makedirs(self.folder, exist_ok=True)
        except OSError as e:
            self.info_lbl.setText(f"Can't use that folder: {e.strerror}")
            return
        if self.app.manager.find_torrent(self.meta.info_hash):
            return self._show_duplicate()
        try:
            self.app.manager.add_torrent(self.source, self.meta, self.folder, self._priorities(), start_now)
        except OSError as e:
            self.info_lbl.setText(f"Couldn't save the torrent: {e.strerror or e}")
            return
        if not start_now:
            platform.notify("Saved for later",
                            f"{self.meta.name} is in your RapidGet list. Start it from there when you're ready.",
                            on_click=self.app.present_window, tag="later")
        self.accept()
