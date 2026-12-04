"""Qt workers with GUI-thread delivery and optional serialized execution."""

import itertools
import traceback

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot


class _Work(QRunnable):
    def __init__(self, owner, identifier, action):
        super().__init__()
        self.owner, self.identifier, self.action = owner, identifier, action

    def run(self):
        try:
            result = self.action()
        except Exception:
            self.owner.completed.emit(self.identifier, None, traceback.format_exc())
        else:
            self.owner.completed.emit(self.identifier, result, "")


class Jobs(QObject):
    completed = Signal(int, object, str)
    busyChanged = Signal(bool)
    failed = Signal(str)

    def __init__(self, parent=None, threads=1):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(threads)
        self._counter = itertools.count()
        self._callbacks = {}
        self.completed.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    @property
    def busy(self):
        return bool(self._callbacks)

    def submit(self, action, success=lambda result: None, error=None):
        identifier = next(self._counter)
        self._callbacks[identifier] = (success, error)
        self.busyChanged.emit(True)
        self.pool.start(_Work(self, identifier, action))

    @Slot(int, object, str)
    def _deliver(self, identifier, result, failure):
        success, error = self._callbacks.pop(identifier)
        try:
            if failure:
                (error or self.failed.emit)(failure)
            else:
                success(result)
        except Exception:
            self.failed.emit(traceback.format_exc())
        finally:
            self.busyChanged.emit(self.busy)
