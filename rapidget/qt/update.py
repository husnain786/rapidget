"""The "Update Available" window of the Windows build."""

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QTextBrowser,
                               QVBoxLayout)

from .. import APP_NAME, VERSION, updater
from ..utils import human_size
from . import icons, tasks


class UpdateDialog(QDialog):
    def __init__(self, app, release, parent=None):
        super().__init__(parent)
        self.app = app
        self.release = release
        self._busy = False
        self._cancel = False
        self.setWindowTitle("Update Available")
        self.setMinimumWidth(500)
        box = QVBoxLayout(self)
        box.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(14)
        art = QLabel()
        art.setPixmap(icons.app_icon().pixmap(48, 48))
        head.addWidget(art, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        title = QLabel(f"{APP_NAME} {release.version} is available")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.25)
        font.setBold(True)
        title.setFont(font)
        text.addWidget(title)
        size = f" The download is {human_size(release.size)}." if release.size else ""
        text.addWidget(self._dim(QLabel(f"You have version {VERSION}.{size}")))
        head.addLayout(text, 1)
        box.addLayout(head)

        if release.notes.strip():
            notes = QTextBrowser(openExternalLinks=True)
            notes.setMarkdown(release.notes)
            notes.setMaximumHeight(220)
            box.addWidget(notes)

        self.progress = QProgressBar(visible=False)
        box.addWidget(self.progress)
        self.status = QLabel(wordWrap=True, visible=False)
        box.addWidget(self.status)

        row = QHBoxLayout()
        row.addStretch(1)
        self.later = QPushButton("Remind Me Later")
        self.later.clicked.connect(self._remind_later)
        row.addWidget(self.later)
        self.now = QPushButton("Update Now", default=True)
        self.now.clicked.connect(self._update_now)
        row.addWidget(self.now)
        box.addLayout(row)
        self.now.setFocus()

    @staticmethod
    def _dim(label):
        label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        return label

    def _remind_later(self):
        self.app.settings["update_remind_after"] = time.time() + updater.REMIND_DELAY
        super().reject()

    def reject(self):
        # Closing the window counts as "Remind Me Later"; during a download it cancels it.
        if self._busy:
            self._cancel = True
            super().reject()
        else:
            self._remind_later()

    def _update_now(self):
        self._busy = True
        self._cancel = False
        self.now.setEnabled(False)
        self.later.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self._show_status("Downloading the update...")
        last = [-1]

        def progress(done, total):
            pct = done * 100 // total if total else -1
            if pct != last[0]:
                last[0] = pct
                tasks.call_in_ui(lambda: self._set_progress(pct))

        tasks.run_in_thread(lambda: updater.download(self.release, progress, lambda: self._cancel),
                            self._downloaded)

    def _set_progress(self, pct):
        if pct >= 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(pct)

    def _downloaded(self, path, err):
        if self._cancel:
            return
        if err is None:
            self._show_status("Installing. RapidGet will restart in a moment.")
            try:
                updater.install(path)
            except OSError as e:
                err = e
            else:
                self.app.really_quit()
                return
        self._busy = False
        self.progress.setVisible(False)
        self._show_status(f"Couldn't update: {getattr(err, 'strerror', None) or err}", error=True)
        self.now.setText("Try Again")
        self.now.setEnabled(True)
        self.later.setEnabled(True)

    def _show_status(self, text, error=False):
        self.status.setText(text)
        if error:
            self.status.setStyleSheet(f"color: {icons.RED.name()};")
        else:
            self.status.setStyleSheet("")
            self._dim(self.status)
        self.status.setVisible(True)
