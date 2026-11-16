"""Table model over DownloadManager.items, plus the sidebar filter proxy."""

from PySide6.QtCore import QAbstractTableModel, QDateTime, QLocale, QModelIndex, QSortFilterProxyModel, Qt

from ..checksum import algorithm_name
from ..utils import category_for, human_size, human_time
from . import icons

NAME, SIZE, STATUS, SPEED, TIME_LEFT, ADDED = range(6)
HEADERS = ["File Name", "Size", "Status", "Speed", "Time Left", "Date Added"]

ITEM_ROLE = Qt.ItemDataRole.UserRole
SORT_ROLE = Qt.ItemDataRole.UserRole + 1

UNFINISHED_TEXT = {
    "queued": "Queued",
    "probing": "Connecting",
    "merging": "Merging",
    "paused": "Paused",
    "failed": "Error",
}


def item_category(it):
    if it.category:
        return it.category
    if it.kind == "video":
        return "Videos"
    if it.kind == "torrent":
        return "Torrents"
    return category_for(it.filename) if it.filename else "Other"


def status_text(it):
    """Short status for the Status column; the progress bar shows the fraction."""
    frac = it.fraction
    if it.kind == "torrent":
        if it.seeding:
            return f"Seeding · ratio {ratio(it):.2f}"
        if it.status == "downloading" and it.detail:
            return it.detail
        if it.status == "downloading" and frac is not None:
            return f"{frac * 100:.1f}% · {it.peers} peer{'s' if it.peers != 1 else ''}"
    if it.status == "completed":
        if it.checksum_state == "verifying":
            return f"Verifying {it.verify_progress * 100:.0f}%"
        if it.checksum_state == "ok":
            return "Complete · Verified"
        if it.checksum_state == "mismatch":
            return "Checksum failed"
        return "Complete"
    if it.status == "downloading":
        if frac is not None:
            return f"{frac * 100:.1f}%"
        return human_size(it.downloaded)
    text = UNFINISHED_TEXT.get(it.status, it.status.capitalize())
    if it.status in ("paused", "failed") and frac:
        text += f" {frac * 100:.0f}%"
    return text


def ratio(it):
    return it.uploaded / it.total if it.total else 0.0


def torrent_tooltip(it):
    lines = []
    if it.status == "downloading" or it.seeding:
        lines.append(f"Seeds: {it.seeds} · Peers: {it.peers}")
    lines.append(f"Uploaded: {human_size(it.uploaded)} (ratio {ratio(it):.2f})")
    if it.seeding and it.upload_speed:
        lines.append(f"Upload speed: {human_size(it.upload_speed)}/s")
    if it.status == "failed":
        lines.insert(0, it.error or "Unknown error")
    return "\n".join(lines)


def checksum_tooltip(it):
    algo = algorithm_name(it.checksum)
    if it.checksum_state == "ok":
        return f"{algo} matches:\n{it.checksum}"
    if it.checksum_state == "mismatch":
        if not it.checksum_actual:
            return it.error or "Couldn't check the file"
        return (f"The file is damaged or not the one expected.\nExpected {algo}: {it.checksum}\n"
                f"Actual: {it.checksum_actual}")
    return f"Checking {algo}"


class DownloadModel(QAbstractTableModel):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.items = list(manager.items)
        self._locale = QLocale()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return HEADERS[section]
            if role == Qt.ItemDataRole.TextAlignmentRole and section in (SIZE, SPEED, TIME_LEFT):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        it = self.items[index.row()]
        col = index.column()
        if role == ITEM_ROLE:
            return it
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(it, col)
        if role == SORT_ROLE:
            return self._sort_key(it, col)
        if role == Qt.ItemDataRole.DecorationRole and col == NAME:
            return icons.file_icon(it.filename or it.suggested_name or "", item_category(it))
        if role == Qt.ItemDataRole.ToolTipRole:
            if col == STATUS and it.status == "completed" and it.checksum_state:
                return checksum_tooltip(it)
            if col == STATUS and it.kind == "torrent":
                return torrent_tooltip(it)
            if col == STATUS and it.status == "failed":
                return it.error or "Unknown error"
            if col == NAME:
                return it.path or it.url
        if role == Qt.ItemDataRole.TextAlignmentRole and col in (SIZE, SPEED, TIME_LEFT):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def _display(self, it, col):
        if col == NAME:
            return it.display_name
        if col == SIZE:
            if it.total:
                return human_size(it.total)
            return human_size(it.downloaded) if it.status == "completed" and it.downloaded else ""
        if col == STATUS:
            return status_text(it)
        if col == SPEED:
            if it.seeding:
                return f"{human_size(it.upload_speed)}/s up" if it.upload_speed else ""
            return f"{human_size(it.speed)}/s" if it.status == "downloading" and it.speed else ""
        if col == TIME_LEFT:
            return human_time(it.eta) if it.status == "downloading" and it.eta is not None else ""
        if col == ADDED:
            dt = QDateTime.fromSecsSinceEpoch(int(it.created))
            return self._locale.toString(dt, QLocale.FormatType.ShortFormat)
        return None

    def _sort_key(self, it, col):
        if col == NAME:
            return it.display_name.lower()
        if col == SIZE:
            return float(it.total or 0)
        if col == STATUS:
            if it.status == "completed":
                return 2.0
            return float(it.fraction or 0)
        if col == SPEED:
            return float(it.speed if it.status == "downloading" else 0)
        if col == TIME_LEFT:
            return float(it.eta) if it.status == "downloading" and it.eta is not None else float("inf")
        if col == ADDED:
            return float(it.created)
        return None

    def row_of(self, item):
        try:
            return self.items.index(item)
        except ValueError:
            return -1

    def on_manager_event(self, event, item):
        row = self.row_of(item)
        if event == "added" and row < 0:
            self.beginInsertRows(QModelIndex(), len(self.items), len(self.items))
            self.items.append(item)
            self.endInsertRows()
        elif event == "removed" and row >= 0:
            self.beginRemoveRows(QModelIndex(), row, row)
            del self.items[row]
            self.endRemoveRows()
        elif row >= 0:
            self.dataChanged.emit(self.index(row, 0), self.index(row, len(HEADERS) - 1))

    def refresh(self):
        """Repaint rows whose progress, speed or ETA may have moved."""
        for row, it in enumerate(self.items):
            if it.status != "completed" or it.speed or it.seeding or it.checksum_state == "verifying":
                self.dataChanged.emit(self.index(row, SIZE), self.index(row, ADDED))


class DownloadFilter(QSortFilterProxyModel):
    """Keeps the rows that belong to the selected sidebar entry."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.key = "all"
        self.setSortRole(SORT_ROLE)
        self.setDynamicSortFilter(True)

    def set_key(self, key):
        self.beginFilterChange()
        self.key = key
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def filterAcceptsRow(self, row, parent):
        return matches(self.sourceModel().items[row], self.key)


def matches(it, key):
    if key == "all":
        return True
    if key == "finished":
        return it.status == "completed"
    if key == "unfinished":
        return it.status != "completed"
    if key == "queue":
        return it.in_queue and it.status != "completed"
    return item_category(it) == key
