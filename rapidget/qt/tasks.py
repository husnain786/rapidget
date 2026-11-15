"""Run blocking work off the UI thread and hand results back to it."""

import threading

from PySide6.QtCore import QObject, Qt, Signal, Slot


class _Dispatcher(QObject):
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _run(self, fn):
        fn()


_dispatcher = None


def init():
    """Create the dispatcher; must be called on the UI thread."""
    global _dispatcher
    _dispatcher = _Dispatcher()


def call_in_ui(fn):
    """Queue fn() to run on the UI thread. Safe to call from any thread."""
    _dispatcher.call.emit(fn)


def run_in_thread(fn, on_done):
    """Run fn() in a daemon thread, then on_done(result, error) on the UI thread."""
    def target():
        try:
            res, err = fn(), None
        except Exception as e:  # noqa: BLE001
            res, err = None, e
        call_in_ui(lambda: on_done(res, err))
    threading.Thread(target=target, daemon=True).start()
