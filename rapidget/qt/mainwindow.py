"""Main window: toolbar, category sidebar, download table and status bar."""

from PySide6.QtCore import QByteArray, QItemSelectionModel, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QGuiApplication, QKeySequence, QPainter, QPalette
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter, QStackedWidget,
                               QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView, QToolBar,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, BRIDGE_PORT, updater
from ..config import ffmpeg_path
from ..utils import human_size
from . import icons
from .model import (ADDED, HEADERS, ITEM_ROLE, NAME, SIZE, SPEED, STATUS, TIME_LEFT, DownloadFilter,
                    DownloadModel, matches)

SIDEBAR = [
    ("all", "All Downloads", None),
    ("Compressed", "Compressed", "all"),
    ("Documents", "Documents", "all"),
    ("Music", "Music", "all"),
    ("Programs", "Programs", "all"),
    ("Videos", "Video", "all"),
    ("Images", "Images", "all"),
    ("Torrents", "Torrents", "all"),
    ("Other", "Other", "all"),
    ("unfinished", "Unfinished", None),
    ("finished", "Finished", None),
    ("queue", "Queue", None),
]

BAR_COLORS = {
    "downloading": icons.BLUE,
    "probing": icons.GREY,
    "queued": icons.GREY,
    "merging": icons.VIOLET,
    "paused": icons.AMBER,
    "failed": icons.RED,
}


class ProgressDelegate(QStyledItemDelegate):
    """Status column: a progress bar with the status text on top."""

    def paint(self, p, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text, opt.text = opt.text, ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, opt.widget)

        it = index.data(ITEM_ROLE)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        text_color = opt.palette.color(QPalette.ColorRole.HighlightedText if selected
                                       else QPalette.ColorRole.Text)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(opt.rect.adjusted(10, 4, -6, -4))
        if it.status == "completed":
            color = {"mismatch": icons.RED, "verifying": icons.BLUE}.get(it.checksum_state, icons.GREEN)
            p.setPen(text_color if selected else color)
            p.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        else:
            track = QColor(text_color)
            track.setAlpha(40 if selected else 28)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(track)
            p.drawRoundedRect(rect, 3, 3)
            frac = it.fraction or 0.0
            if frac > 0:
                fill = QColor(text_color if selected else BAR_COLORS.get(it.status, icons.BLUE))
                fill.setAlpha(90 if selected else 150)
                p.setBrush(fill)
                p.drawRoundedRect(QRectF(rect.x(), rect.y(), max(6.0, rect.width() * frac), rect.height()),
                                  3, 3)
            p.setPen(text_color)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()


class Banner(QFrame):
    def __init__(self, color, button_text=None, on_button=None):
        super().__init__()
        tint = QColor(color)
        tint.setAlpha(45)
        self.setObjectName("banner")
        self.setStyleSheet(f"#banner {{ background: rgba({tint.red()},{tint.green()},{tint.blue()},{tint.alpha()});"
                           f" border-bottom: 1px solid {QColor(color).name()}; }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        self.label = QLabel(wordWrap=True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.label, 1)
        if button_text:
            btn = QPushButton(button_text)
            btn.clicked.connect(on_button)
            row.addWidget(btn)
        self.hide()


class MainWindow(QMainWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.manager = app.manager
        self.settings = app.settings
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icons.app_icon())
        self.resize(1040, 620)
        self._told_closed = False

        self.model = DownloadModel(self.manager, self)
        self.proxy = DownloadFilter(self)
        self.proxy.setSourceModel(self.model)

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_body()
        self._build_statusbar()
        self._restore_state()

        self.update_banners()
        self.refresh()

    def _action(self, text, slot, icon=None, shortcut=None, icon_text=None, tip=None):
        act = QAction(text, self)
        if icon:
            act.setIcon(icons.icon(icon))
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
            act.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        if icon_text:
            act.setIconText(icon_text)
        if tip:
            act.setToolTip(tip)
        act.triggered.connect(slot)
        return act

    def _build_actions(self):
        app = self.app
        self.act_add = self._action("&Add URL...", lambda: app.show_add_url(), "add", "Ctrl+N", "Add URL",
                                    "Add a download link (Ctrl+N)")
        self.act_open_torrent = self._action("Open &Torrent File...", lambda: app.show_open_torrent(),
                                             shortcut="Ctrl+O")
        self.act_stop_seeding = self._action("Stop &Seeding", self.stop_seeding_selected)
        self.act_playlist = self._action("Download &Playlist...", lambda: app.show_playlist(), "Videos",
                                         "Ctrl+Shift+N", tip="Download a whole playlist or channel")
        self.act_start_queue = self._action("&Start Queue", self.start_queue, "queue", icon_text="Start Queue",
                                            tip="Start the downloads in the queue")
        self.act_stop_queue = self._action("S&top Queue", lambda: self.manager.stop_queue(), "queue-stop",
                                           icon_text="Stop Queue")
        self.act_scheduler = self._action("Sc&heduler...", lambda: app.show_scheduler(), "scheduler",
                                          icon_text="Scheduler", tip="Start or stop the queue at set times")
        self.act_add_queue = self._action("Add to &Queue", lambda: self._set_queue(True))
        self.act_remove_queue = self._action("Remove from Q&ueue", lambda: self._set_queue(False))
        self.act_verify = self._action("&Verify Checksum...", self.verify_selected)
        self.act_resume = self._action("&Resume", self.resume_selected, "resume")
        self.act_pause = self._action("&Pause", self.pause_selected, "pause")
        self.act_delete = self._action("&Delete...", self.delete_selected, "delete", icon_text="Delete",
                                       tip="Remove the selected downloads (Delete)")
        self.act_resume_all = self._action("Resume A&ll", lambda: self.manager.resume_all(), "resume")
        self.act_pause_all = self._action("Pause &All", lambda: self.manager.pause_all(), "pause-all")
        self.act_clear = self._action("Delete &Completed", self.delete_completed, "delete-completed",
                                      tip="Remove finished downloads from the list (files are kept)")
        self.act_options = self._action("&Preferences...", lambda: app.show_preferences(), "options",
                                        "Ctrl+,", "Options", "Preferences (Ctrl+,)")
        self.act_extension = self._action("Browser &Extension Setup...", lambda: app.show_extension_help(),
                                          "extension", icon_text="Extension",
                                          tip="Set up the Chrome / Brave extension")
        self.act_open_dir = self._action("&Open Download Folder", lambda: app.open_download_dir(), "folder")
        self.act_about = self._action("&About RapidGet", lambda: app.show_about())
        self.act_close = self._action("&Close Window", self.close)
        self.act_close.setShortcut(QKeySequence("Ctrl+W"))
        self.act_quit = self._action("&Quit", lambda: app.really_quit(), shortcut="Ctrl+Q")
        self.act_open = self._action("&Open", lambda: self._for_selected(app.open_file, first_only=True))
        self.act_folder = self._action("Open &Folder", lambda: self._for_selected(app.show_in_folder,
                                                                                  first_only=True), "folder")
        self.act_copy_url = self._action("&Copy URL", self.copy_url, "copy")
        self.act_remove = self._action("Re&move", lambda: self.delete_selected())
        self.act_remove_file = self._action("Remove and Delete &File",
                                            lambda: self.delete_selected(delete_file=True))
        self.act_delete.setShortcut(QKeySequence(QKeySequence.StandardKey.Delete))
        self.act_delete.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

    def _build_menus(self):
        bar = self.menuBar()
        m = bar.addMenu("&File")
        m.addAction(self.act_add)
        m.addAction(self.act_playlist)
        m.addAction(self.act_open_torrent)
        m.addAction(self.act_open_dir)
        m.addSeparator()
        m.addAction(self.act_close)
        m.addAction(self.act_quit)
        m = bar.addMenu("&Downloads")
        for a in (self.act_resume, self.act_pause, self.act_stop_seeding, None, self.act_resume_all,
                  self.act_pause_all, None, self.act_start_queue, self.act_stop_queue, self.act_scheduler, None,
                  self.act_delete, self.act_clear):
            m.addSeparator() if a is None else m.addAction(a)
        m = bar.addMenu("&Tools")
        m.addAction(self.act_scheduler)
        m.addAction(self.act_options)
        m.addAction(self.act_extension)
        m = bar.addMenu("&Help")
        m.addAction(self.act_extension)
        if updater.supported():
            m.addAction(self._action("Check for &Updates...", lambda: self.app.check_for_updates(manual=True)))
        m.addAction(self.act_about)

    def _build_toolbar(self):
        tb = QToolBar("Main toolbar", self)
        tb.setObjectName("main-toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(30, 30))
        for a in (self.act_add, None, self.act_resume, self.act_pause, self.act_delete, None,
                  self.act_pause_all, self.act_clear, None, self.act_start_queue, self.act_stop_queue,
                  self.act_scheduler, None, self.act_options, self.act_extension):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.addToolBar(tb)

    def _build_body(self):
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.ffmpeg_banner = Banner(icons.AMBER, "Check again", self._recheck_ffmpeg)
        self.ffmpeg_banner.label.setText("ffmpeg is not installed, so HD video (720p and up) and MP3 are "
                                         "unavailable. Install it with: sudo apt install ffmpeg")
        self.bridge_banner = Banner(icons.RED)
        outer.addWidget(self.ffmpeg_banner)
        outer.addWidget(self.bridge_banner)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        outer.addWidget(split, 1)

        self.sidebar = QTreeWidget()
        self.sidebar.setColumnCount(2)
        self.sidebar.setHeaderHidden(True)
        self.sidebar.setRootIsDecorated(False)
        self.sidebar.setIndentation(14)
        self.sidebar.setIconSize(QSize(20, 20))
        self.sidebar.setFrameShape(QFrame.Shape.NoFrame)
        self.sidebar.header().setStretchLastSection(False)
        self.sidebar.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.sidebar.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.sidebar_items = {}
        for key, label, parent in SIDEBAR:
            node = QTreeWidgetItem([label, ""])
            node.setData(0, Qt.ItemDataRole.UserRole, key)
            node.setIcon(0, icons.icon(key))
            node.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if parent:
                self.sidebar_items[parent].addChild(node)
            else:
                self.sidebar.addTopLevelItem(node)
            self.sidebar_items[key] = node
        self.sidebar.expandAll()
        self.sidebar.setItemsExpandable(False)
        self.sidebar.setCurrentItem(self.sidebar_items["all"])
        self.sidebar.currentItemChanged.connect(self._on_sidebar)
        split.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        split.addWidget(self.stack)
        split.setStretchFactor(1, 1)
        split.setSizes([210, 830])

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setSortingEnabled(True)
        self.table.setIconSize(QSize(20, 20))
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.doubleClicked.connect(self._on_double_click)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 14)
        self.table.setItemDelegateForColumn(STATUS, ProgressDelegate(self.table))
        self.table.addAction(self.act_delete)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setStretchLastSection(True)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_actions())
        self.stack.addWidget(self.table)

        self.empty = self._build_empty()
        self.stack.addWidget(self.empty)
        self.setCentralWidget(central)

    def _build_empty(self):
        page = QWidget()
        page.setAutoFillBackground(True)
        page.setBackgroundRole(QPalette.ColorRole.Base)
        box = QVBoxLayout(page)
        box.addStretch(1)
        art = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        art.setPixmap(icons.icon("all").pixmap(64, 64))
        box.addWidget(art)
        title = QLabel("No downloads yet", alignment=Qt.AlignmentFlag.AlignCenter)
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.4)
        font.setBold(True)
        title.setFont(font)
        box.addWidget(title)
        hint = QLabel("Paste a link or magnet with Add URL, or use the Download button on videos in Chrome "
                      "or Brave.",
                      alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        hint.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        box.addWidget(hint)
        btn = QPushButton("Add URL")
        btn.setProperty("primary", True)
        btn.clicked.connect(lambda: self.app.show_add_url())
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(btn)
        row.addStretch(1)
        box.addSpacing(8)
        box.addLayout(row)
        box.addStretch(2)
        return page

    def _build_statusbar(self):
        sb = self.statusBar()
        self.stats_label = QLabel()
        sb.addWidget(self.stats_label, 1)
        self.bridge_label = QLabel()
        sb.addPermanentWidget(self.bridge_label)

    def _restore_state(self):
        header = self.table.horizontalHeader()
        defaults = {NAME: 340, SIZE: 90, STATUS: 150, SPEED: 100, TIME_LEFT: 90, ADDED: 150}
        widths = self._setting("column_widths")
        if not isinstance(widths, list) or len(widths) != len(HEADERS):
            widths = [defaults[c] for c in range(len(HEADERS))]
        for col, width in enumerate(widths):
            header.resizeSection(col, max(40, int(width)))
        col, order = ADDED, Qt.SortOrder.DescendingOrder
        saved = self._setting("sort")
        if isinstance(saved, list) and len(saved) == 2 and 0 <= saved[0] < len(HEADERS):
            col = saved[0]
            order = Qt.SortOrder.AscendingOrder if saved[1] == "asc" else Qt.SortOrder.DescendingOrder
        self.table.sortByColumn(col, order)
        geometry = self._setting("window_geometry")
        if isinstance(geometry, str):
            self.restoreGeometry(QByteArray.fromBase64(geometry.encode()))

        self._save_timer = QTimer(self, singleShot=True, interval=600)
        self._save_timer.timeout.connect(self._save_columns)
        header.sectionResized.connect(lambda *_: self._save_timer.start())
        header.sortIndicatorChanged.connect(self._save_sort)

    def _setting(self, key):
        try:
            return self.settings[key]
        except KeyError:
            return None

    def _save_columns(self):
        header = self.table.horizontalHeader()
        self.settings["column_widths"] = [header.sectionSize(c) for c in range(len(HEADERS))]

    def _save_sort(self, col, order):
        self.settings["sort"] = [col, "asc" if order == Qt.SortOrder.AscendingOrder else "desc"]

    def save_geometry(self):
        self.settings["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode()

    def closeEvent(self, event):
        self.save_geometry()
        if self.app.quitting:
            event.accept()
            return
        # Keep running in the background so the browser button keeps working.
        event.ignore()
        self.hide()
        self.app.on_main_window_hidden()

    def on_manager_event(self, event, item):
        self.model.on_manager_event(event, item)
        self._update_counts()
        self._update_empty()
        self._update_actions()

    def refresh(self):
        self.model.refresh()
        mgr = self.manager
        active = [i for i in mgr.items if i.status in ("downloading", "merging", "probing")]
        queued = sum(1 for i in mgr.items if i.status == "queued")
        seeding = sum(1 for i in mgr.items if i.seeding)
        parts = [f"{len(active)} active"]
        if queued:
            parts.append(f"{queued} queued")
        if seeding:
            parts.append(f"{seeding} seeding")
        if mgr.queue_running:
            parts.append("queue running")
        elif self.app.next_scheduled_start():
            parts.append(f"queue starts {self.app.next_scheduled_start()}")
        if active:
            parts.append(f"{human_size(sum(i.speed for i in active))}/s")
        parts.append(f"{len(mgr.items)} total")
        self.stats_label.setText("   ·   ".join(parts))
        self._update_counts()
        self._update_empty()
        self._update_actions()

    def _update_counts(self):
        items = list(self.manager.items)
        dim = self.palette().color(QPalette.ColorRole.PlaceholderText)
        for key, node in self.sidebar_items.items():
            node.setText(1, str(sum(1 for it in items if matches(it, key))))
            node.setForeground(1, dim)

    def _update_empty(self):
        self.stack.setCurrentWidget(self.table if self.manager.items else self.empty)

    def update_banners(self):
        has_ff = ffmpeg_path() is not None
        self.ffmpeg_banner.setVisible(not has_ff)
        err = self.app.bridge.error
        if err:
            self.bridge_banner.label.setText(
                f"The browser extension can't reach RapidGet: port {BRIDGE_PORT} is busy ({err}). "
                "Close the other program using it and restart RapidGet.")
            self.bridge_label.setText("Browser link: not running")
            self.bridge_label.setToolTip(err)
        else:
            self.bridge_label.setText(f"Browser link: ready (port {BRIDGE_PORT})")
            self.bridge_label.setToolTip("The Chrome / Brave extension can send downloads to RapidGet")
        self.bridge_banner.setVisible(bool(err))

    def _recheck_ffmpeg(self):
        self.update_banners()
        if ffmpeg_path():
            self.toast("ffmpeg found. HD video and MP3 are available")

    def toast(self, text):
        self.statusBar().showMessage(text, 4000)

    def _on_sidebar(self, current, _previous):
        if current:
            self.proxy.set_key(current.data(0, Qt.ItemDataRole.UserRole))
            self._update_actions()

    def selected_items(self):
        rows = self.table.selectionModel().selectedRows()
        return [self.proxy.data(idx, ITEM_ROLE) for idx in sorted(rows, key=lambda i: i.row())]

    def _for_selected(self, fn, first_only=False):
        items = self.selected_items()
        for it in items[:1] if first_only else items:
            fn(it)

    def _update_actions(self):
        sel = self.selected_items()
        self.act_resume.setEnabled(any(i.status in ("paused", "failed") for i in sel))
        self.act_pause.setEnabled(any(i.is_active or i.status == "queued" for i in sel))
        self.act_delete.setEnabled(bool(sel))
        self.act_clear.setEnabled(any(i.status == "completed" for i in self.manager.items))
        self.act_pause_all.setEnabled(any(i.is_active or i.status == "queued" for i in self.manager.items))
        self.act_resume_all.setEnabled(any(i.status in ("paused", "failed") for i in self.manager.items))
        self.act_stop_seeding.setEnabled(any(i.seeding for i in sel))
        pending = self.manager.queue_pending()
        self.act_start_queue.setEnabled(any(i.status in ("paused", "failed") for i in pending)
                                        or any(i.in_queue and i.status == "failed" for i in self.manager.items))
        self.act_stop_queue.setEnabled(any(i.is_active or i.status == "queued" for i in pending))

    def resume_selected(self):
        for it in self.selected_items():
            self.manager.resume(it)

    def start_queue(self):
        if not self.manager.start_queue():
            self.toast("The queue is empty. Use Download Later or Add to Queue to put downloads in it")

    def _set_queue(self, on):
        for it in self.selected_items():
            if it.status != "completed":
                self.manager.set_in_queue(it, on)

    def verify_selected(self):
        items = self.selected_items()
        if items:
            from .dialogs import VerifyDialog
            VerifyDialog(self.app, items[0], self).exec()

    def stop_seeding_selected(self):
        for it in self.selected_items():
            self.manager.stop_seeding(it)

    def pause_selected(self):
        for it in self.selected_items():
            if it.is_active or it.status == "queued":
                self.manager.pause(it)

    def copy_url(self):
        urls = [it.page_url or it.url for it in self.selected_items()]
        if urls:
            QGuiApplication.clipboard().setText("\n".join(urls))
            self.toast("Link copied" if len(urls) == 1 else f"{len(urls)} links copied")

    def delete_selected(self, delete_file=False):
        items = self.selected_items()
        if not items:
            return
        if len(items) == 1:
            text = f"Remove “{items[0].display_name}” from the list?"
        else:
            text = f"Remove {len(items)} downloads from the list?"
        box = QMessageBox(QMessageBox.Icon.Question, "Remove Downloads", text, parent=self)
        if any(i.status != "completed" for i in items):
            box.setInformativeText("Unfinished downloads lose their partial data.")
        check = QCheckBox("Also delete the downloaded file" if len(items) == 1
                          else "Also delete the downloaded files")
        check.setChecked(delete_file)
        box.setCheckBox(check)
        remove = box.addButton("Remove", QMessageBox.ButtonRole.DestructiveRole)
        remove.setProperty("primary", True)
        remove.style().polish(remove)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(remove)
        box.exec()
        if box.clickedButton() is remove:
            for it in items:
                self.manager.remove(it, delete_file=check.isChecked())

    def delete_completed(self):
        done = sum(1 for i in self.manager.items if i.status == "completed")
        if not done:
            return
        answer = QMessageBox.question(
            self, "Delete Completed",
            f"Remove {done} finished download{'s' if done != 1 else ''} from the list? "
            "The files stay on disk.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Yes:
            self.manager.clear_completed()

    def _on_double_click(self, index):
        it = self.proxy.data(index, ITEM_ROLE)
        if it.status == "completed":
            self.app.open_file(it)
        elif it.is_active or it.status == "queued":
            self.manager.pause(it)
        else:
            self.manager.resume(it)

    def _context_menu(self, pos):
        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        if not self.table.selectionModel().isRowSelected(index.row(), index.parent()):
            self.table.selectionModel().select(
                index, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        items = self.selected_items()
        first = items[0]
        self.act_open.setEnabled(len(items) == 1 and first.status == "completed")
        self.act_folder.setEnabled(len(items) == 1 and bool(first.directory))
        self._update_actions()
        menu = QMenu(self)
        actions = [self.act_open, self.act_folder, None, self.act_resume, self.act_pause]
        if any(i.seeding for i in items):
            actions.append(self.act_stop_seeding)
        unfinished = [i for i in items if i.status != "completed"]
        if any(not i.in_queue for i in unfinished):
            actions.append(self.act_add_queue)
        if any(i.in_queue for i in unfinished):
            actions.append(self.act_remove_queue)
        if len(items) == 1 and first.kind == "http" and first.status == "completed":
            actions.append(self.act_verify)
        actions += [None, self.act_copy_url, None, self.act_remove, self.act_remove_file]
        for a in actions:
            menu.addSeparator() if a is None else menu.addAction(a)
        menu.exec(self.table.viewport().mapToGlobal(pos))
