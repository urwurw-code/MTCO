"""Background task helpers for the GUI (QThreadPool-based)."""

from __future__ import annotations

import logging
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

log = logging.getLogger(__name__)


class WorkerSignals(QObject):
    finished = Signal(int, object, object)  # task id, result, error text


class FunctionWorker(QRunnable):
    def __init__(self, task_id: int, fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        super().__init__()
        self.task_id = task_id
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        result: Any = None
        error: str | None = None
        try:
            result = self.fn(*self.args, **self.kwargs)
        except Exception as exc:  # deliver all failures to the GUI thread
            log.error("Background task failed: %s\n%s", exc, traceback.format_exc())
            error = str(exc) or exc.__class__.__name__
        self.signals.finished.emit(self.task_id, result, error)


class TaskRunner(QObject):
    """Submit callables to a thread pool; callbacks always run in the GUI thread.

    Delivery works by connecting each worker's signal to a method of this
    QObject (which lives in the GUI thread), so Qt uses a queued connection.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool.globalInstance()
        self._next_id = 1
        self._workers: dict[int, FunctionWorker] = {}
        self._callbacks: dict[int, tuple[Callable[[Any], None] | None, Callable[[str], None] | None, Callable[[], None] | None]] = {}

    def submit(
        self,
        fn: Callable[..., Any],
        *args: Any,
        on_result: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_finished: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> int:
        task_id = self._next_id
        self._next_id += 1
        worker = FunctionWorker(task_id, fn, args, kwargs)
        worker.signals.finished.connect(self._handle_finished)
        self._workers[task_id] = worker
        self._callbacks[task_id] = (on_result, on_error, on_finished)
        self._pool.start(worker)
        return task_id

    @Slot(int, object, object)
    def _handle_finished(self, task_id: int, result: object, error: object) -> None:
        callbacks = self._callbacks.pop(task_id, (None, None, None))
        self._workers.pop(task_id, None)
        on_result, on_error, on_finished = callbacks
        try:
            if error:
                if on_error is not None:
                    on_error(str(error))
            elif on_result is not None:
                on_result(result)
        finally:
            if on_finished is not None:
                on_finished()
