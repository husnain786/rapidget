"""Add URL, Preferences, Browser Extension Setup and About dialogs."""

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QPalette
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
                               QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, BRIDGE_PORT, VERSION, platform
from ..torrent import INSTALL_HINT as TORRENT_HINT
from ..torrent import available as torrent_available
from . import icons

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXTENSION_DIR = os.path.join(PROJECT_DIR, "extension")
HOMEPAGE = "https://github.com/husnain786/rapidget"
SEED_MODES = [("stop", "Stop"), ("ratio", "Seed until the ratio below"), ("forever", "Keep seeding")]


def _dim(label):
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
    return label


class AddUrlDialog(QDialog):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("Add Download")
        self.setMinimumWidth(520)
        box = QVBoxLayout(self)
        box.setSpacing(10)
        box.addWidget(QLabel("Paste a link to a file (PDF, ZIP, ISO...), a video page (YouTube and others) "
                             "or a magnet link.", wordWrap=True))
        self.entry = QLineEdit(placeholderText="https://")
        self.entry.setClearButtonEnabled(True)
        box.addWidget(self.entry)
        self.error = QLabel(wordWrap=True)
        self.error.setStyleSheet(f"color: {icons.RED.name()};")
        self.error.hide()
        box.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        open_torrent = buttons.addButton("Open Torrent File...", QDialogButtonBox.ButtonRole.ActionRole)
        open_torrent.clicked.connect(self._open_torrent)
        go = buttons.addButton("Download", QDialogButtonBox.ButtonRole.AcceptRole)
        go.setDefault(True)
        go.setProperty("primary", True)
        buttons.accepted.connect(self._go)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

        text = QGuiApplication.clipboard().text().strip()
        if text.startswith(("http://", "https://", "magnet:?")) and "\n" not in text:
            self.entry.setText(text)
            self.entry.selectAll()

    def _go(self):
        url = self.entry.text().strip()
        if not url.startswith(("http://", "https://", "magnet:?")) or len(url) < 10 or " " in url:
            self.error.setText("Please enter a link starting with http://, https:// or magnet:")
            self.error.show()
            self.entry.setFocus()
            return
        self.accept()
        self.app.open_popup(url)

    def _open_torrent(self):
        self.accept()
        self.app.show_open_torrent()


class PreferencesDialog(QDialog):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        s = app.settings
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(560)
        box = QVBoxLayout(self)
        box.setSpacing(12)

        saving = QGroupBox("Saving")
        form = QFormLayout(saving)
        self.dir_edit = QLineEdit(s["download_dir"], readOnly=True)
        pick = QPushButton("Browse...")
        pick.clicked.connect(self._pick_dir)
        row = QHBoxLayout()
        row.addWidget(self.dir_edit, 1)
        row.addWidget(pick)
        form.addRow("Download folder:", row)
        self.categorize = self._check(form, "Sort into folders", "categorize",
                                      "Videos, Music, Documents, Compressed, Programs...")
        box.addWidget(saving)

        speed = QGroupBox("Speed")
        form = QFormLayout(speed)
        conns = QSpinBox(minimum=1, maximum=32, value=int(s["connections"]))
        conns.setToolTip("More connections are faster on most servers")
        conns.valueChanged.connect(lambda v: s.__setitem__("connections", v))
        form.addRow("Connections per download:", conns)
        active = QSpinBox(minimum=1, maximum=10, value=int(s["max_active"]))
        active.valueChanged.connect(self._set_max_active)
        form.addRow("Downloads at the same time:", active)
        box.addWidget(speed)

        torrents = QGroupBox("Torrents")
        form = QFormLayout(torrents)
        self.seed_mode = QComboBox()
        for key, label in SEED_MODES:
            self.seed_mode.addItem(label, key)
        self.seed_mode.setCurrentIndex(max(0, self.seed_mode.findData(s["seed_mode"])))
        self.seed_mode.currentIndexChanged.connect(self._set_seed_mode)
        form.addRow("When a torrent finishes:", self.seed_mode)
        self.seed_ratio = QDoubleSpinBox(minimum=0.1, maximum=50.0, singleStep=0.1, decimals=1,
                                         value=float(s["seed_ratio"]))
        self.seed_ratio.setToolTip("Uploaded data divided by the download size")
        self.seed_ratio.valueChanged.connect(lambda v: s.__setitem__("seed_ratio", round(v, 1)))
        self.seed_ratio.setEnabled(s["seed_mode"] == "ratio")
        form.addRow("Seed ratio:", self.seed_ratio)
        if not torrent_available():
            form.addRow(_dim(QLabel(TORRENT_HINT, wordWrap=True)))
        box.addWidget(torrents)

        integration = QGroupBox("Browser and desktop")
        form = QFormLayout(integration)
        self._check(form, "Take over browser downloads", "browser_capture",
                    "Files you download in Chrome or Brave go to RapidGet")
        self._check(form, "Ask before each browser download", "confirm_downloads",
                    "Show the Download File Info window (name, folder, Start or Later)")
        self._check(form, "Notify when a download finishes", "notify_on_complete")
        auto = QCheckBox("Start at login (in the background)", checked=platform.autostart_enabled())
        auto.setToolTip("Needed so the browser button works right away")
        auto.toggled.connect(self._set_autostart)
        form.addRow(auto)
        box.addWidget(integration)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def _check(self, form, text, key, tip=None):
        s = self.app.settings
        check = QCheckBox(text, checked=bool(s[key]))
        if tip:
            check.setToolTip(tip)
        check.toggled.connect(lambda on: s.__setitem__(key, on))
        form.addRow(check)
        return check

    def _set_seed_mode(self, _index):
        mode = self.seed_mode.currentData()
        self.app.settings["seed_mode"] = mode
        self.seed_ratio.setEnabled(mode == "ratio")

    def _set_max_active(self, value):
        self.app.settings["max_active"] = value
        self.app.manager.schedule()

    def _set_autostart(self, on):
        try:
            platform.set_autostart(on)
        except OSError as e:
            check = self.sender()
            check.blockSignals(True)
            check.setChecked(not on)
            check.blockSignals(False)
            self.app.toast(f"Couldn't change start at login: {e.strerror or e}")

    def _pick_dir(self):
        path = QFileDialog.getExistingDirectory(self, "Choose download folder", self.app.settings["download_dir"])
        if path:
            self.app.settings["download_dir"] = path
            self.dir_edit.setText(path)


class ExtensionHelpDialog(QDialog):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("Browser Extension Setup")
        self.setMinimumWidth(560)
        box = QVBoxLayout(self)
        box.setSpacing(12)
        box.addWidget(QLabel("The extension adds a Download button on top of videos and sends your browser "
                             "downloads to RapidGet. Install it once in Chrome or Brave:", wordWrap=True))

        steps = QWidget()
        grid = QFormLayout(steps)
        grid.setVerticalSpacing(8)
        for i, (title, detail) in enumerate([
            ("Open the extensions page", "Chrome: chrome://extensions, Brave: brave://extensions"),
            ("Turn on Developer mode", "The switch in the top-right corner"),
            ("Click Load unpacked", "Then choose the folder below"),
            ("Pin it (optional)", "Puzzle icon, then pin RapidGet for the on/off popup"),
        ], 1):
            num = QLabel(f"{i}.")
            font = num.font()
            font.setBold(True)
            num.setFont(font)
            text = QLabel(f"<b>{title}</b><br>{detail}")
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addRow(num, text)
        box.addWidget(steps)

        group = QGroupBox("Extension folder")
        row = QHBoxLayout(group)
        path = QLineEdit(EXTENSION_DIR, readOnly=True)
        path.setCursorPosition(0)
        row.addWidget(path, 1)
        copy = QToolButton(icon=icons.icon("copy"), text="Copy", toolTip="Copy the folder path")
        copy.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        copy.clicked.connect(self._copy)
        row.addWidget(copy)
        box.addWidget(group)

        err = app.bridge.error
        status = QLabel(wordWrap=True)
        if err:
            status.setText(f"Browser link is not running: port {BRIDGE_PORT} is busy ({err}).")
            status.setStyleSheet(f"color: {icons.RED.name()};")
        else:
            status.setText(f"Browser link is ready on port {BRIDGE_PORT}. RapidGet must be running (it can run "
                           "in the background) for the button to work, so keep Start at login turned on "
                           "in Preferences.")
            _dim(status)
        box.addWidget(status)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def _copy(self):
        QGuiApplication.clipboard().setText(EXTENSION_DIR)
        self.sender().setText("Copied")


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"About {APP_NAME}")
        box = QVBoxLayout(self)
        box.setSpacing(6)
        box.setContentsMargins(32, 24, 32, 16)
        art = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        art.setPixmap(icons.app_icon().pixmap(96, 96))
        box.addWidget(art)
        name = QLabel(APP_NAME, alignment=Qt.AlignmentFlag.AlignCenter)
        font = name.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        name.setFont(font)
        box.addWidget(name)
        box.addWidget(_dim(QLabel(f"Version {VERSION}", alignment=Qt.AlignmentFlag.AlignCenter)))
        box.addSpacing(8)
        box.addWidget(QLabel("Multi-connection download manager with video support.",
                             alignment=Qt.AlignmentFlag.AlignCenter))
        link = QLabel(f'<a href="{HOMEPAGE}">{HOMEPAGE.removeprefix("https://")}</a>',
                      alignment=Qt.AlignmentFlag.AlignCenter, openExternalLinks=True)
        box.addWidget(link)
        box.addWidget(_dim(QLabel("Free software under the GNU General Public License v3.0.",
                                  alignment=Qt.AlignmentFlag.AlignCenter)))
        box.addSpacing(10)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
