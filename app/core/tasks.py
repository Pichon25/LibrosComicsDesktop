"""Gestor de tareas en segundo plano basado en QThreadPool.

Cada tarea recibe un JobContext (progreso + cancelación) y se registra en la tabla `tasks`.
"""
from __future__ import annotations

import itertools
import logging
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from app.core.jobs import Cancelled, JobContext
from app.database.repositories import TaskRepo

log = logging.getLogger(__name__)
_ids = itertools.count(1)


@dataclass
class TaskInfo:
    id: int
    kind: str
    title: str
    status: str = "queued"  # queued | running | paused | done | failed | cancelled
    done: int = 0
    total: int = 0
    message: str = ""
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    rate: float = 0.0  # unidades/segundo
    context: JobContext | None = None
    db_id: int | None = None
    result: Any = None
    ref: Any = None  # referencia externa (p. ej. id de descarga)

    @property
    def fraction(self) -> float:
        return (self.done / self.total) if self.total else 0.0

    @property
    def eta_seconds(self) -> float | None:
        if self.rate <= 0 or not self.total:
            return None
        return max(0.0, (self.total - self.done) / self.rate)


class _Signals(QObject):
    progress = Signal(int, int, int, str)  # task id, done, total, msg
    finished = Signal(int, object)
    failed = Signal(int, str)
    cancelled = Signal(int)


class _Runnable(QRunnable):
    def __init__(self, info: TaskInfo, fn: Callable, signals: _Signals):
        super().__init__()
        self.info = info
        self.fn = fn
        self.signals = signals
        self.setAutoDelete(True)

    def run(self):
        ctx = self.info.context
        try:
            if ctx.is_cancelled():
                raise Cancelled()
            self.signals.progress.emit(self.info.id, 0, 0, "Iniciando…")
            result = self.fn(ctx)
            self.signals.finished.emit(self.info.id, result)
        except Cancelled:
            self.signals.cancelled.emit(self.info.id)
        except Exception as exc:  # noqa: BLE001 - se informa al usuario
            log.error("Error en tarea '%s':\n%s", self.info.title, traceback.format_exc())
            self.signals.failed.emit(self.info.id, str(exc) or type(exc).__name__)


class TaskManager(QObject):
    taskAdded = Signal(object)
    taskUpdated = Signal(object)
    taskFinished = Signal(object)

    def __init__(self, repo: TaskRepo, max_workers: int = 2, max_downloads: int = 2):
        super().__init__()
        self.repo = repo
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(max(1, int(max_workers)))
        # Las descargas tienen su propio límite de simultaneidad
        self.download_pool = QThreadPool()
        self.download_pool.setMaxThreadCount(max(1, int(max_downloads)))
        self.tasks: dict[int, TaskInfo] = {}
        self._callbacks: dict[int, tuple[Callable | None, Callable | None]] = {}
        self._signals = _Signals()
        self._signals.progress.connect(self._on_progress)
        self._signals.finished.connect(self._on_finished)
        self._signals.failed.connect(self._on_failed)
        self._signals.cancelled.connect(self._on_cancelled)

    def set_max_workers(self, n: int) -> None:
        self.pool.setMaxThreadCount(max(1, int(n)))

    def set_max_downloads(self, n: int) -> None:
        self.download_pool.setMaxThreadCount(max(1, int(n)))

    def submit(self, kind: str, title: str, fn: Callable[[JobContext], Any],
               on_done: Callable[[Any], None] | None = None,
               on_error: Callable[[str], None] | None = None, ref: Any = None) -> TaskInfo:
        tid = next(_ids)
        info = TaskInfo(id=tid, kind=kind, title=title, ref=ref)
        info.context = JobContext(lambda d, t, m, _id=tid: self._signals.progress.emit(_id, d, t, m))
        try:
            info.db_id = self.repo.start(kind, title)
        except Exception:  # noqa: BLE001
            log.exception("No se pudo registrar la tarea")
        self.tasks[tid] = info
        self._callbacks[tid] = (on_done, on_error)
        self.taskAdded.emit(info)
        pool = self.download_pool if kind == "download" else self.pool
        pool.start(_Runnable(info, fn, self._signals))
        return info

    def cancel(self, task_id: int) -> None:
        info = self.tasks.get(task_id)
        if info and info.context and info.status in ("queued", "running", "paused"):
            info.context.cancel()
            info.message = "Cancelando…"
            self.taskUpdated.emit(info)

    def toggle_pause(self, task_id: int) -> None:
        info = self.tasks.get(task_id)
        if not info or not info.context or info.status not in ("running", "paused", "queued"):
            return
        if info.context.paused:
            info.context.resume()
            info.status = "running"
        else:
            info.context.pause()
            info.status = "paused"
        self.taskUpdated.emit(info)

    def by_ref(self, kind: str, ref: Any) -> TaskInfo | None:
        for t in self.tasks.values():
            if t.kind == kind and t.ref == ref and t.status in ("queued", "running", "paused"):
                return t
        return None

    def active(self) -> list[TaskInfo]:
        return [t for t in self.tasks.values() if t.status in ("queued", "running", "paused")]

    def cancel_all(self) -> None:
        for t in self.active():
            self.cancel(t.id)

    def clear_finished(self) -> None:
        for tid in [t.id for t in self.tasks.values() if t.status not in ("queued", "running", "paused")]:
            self.tasks.pop(tid, None)
            self._callbacks.pop(tid, None)

    # --- slots (hilo principal) ---
    def _on_progress(self, tid: int, done: int, total: int, msg: str):
        info = self.tasks.get(tid)
        if not info:
            return
        if info.status == "queued":
            info.status = "running"
            info.started_at = time.time()
        elapsed = max(0.001, time.time() - info.started_at)
        info.done, info.total = done, total
        if msg:
            info.message = msg
        info.rate = done / elapsed if done else 0.0
        self.taskUpdated.emit(info)

    def _finish(self, info: TaskInfo, status: str, message: str):
        info.status = status
        info.finished_at = time.time()
        info.message = message
        if info.db_id:
            try:
                self.repo.finish(info.db_id, status, message)
            except Exception:  # noqa: BLE001
                log.exception("No se pudo actualizar la tarea")
        self.taskUpdated.emit(info)
        self.taskFinished.emit(info)

    def _on_finished(self, tid: int, result):
        info = self.tasks.get(tid)
        if not info:
            return
        info.result = result
        summary = getattr(result, "summary", None)
        msg = summary() if callable(summary) else "Completado"
        if info.total:
            info.done = info.total
        self._finish(info, "done", msg)
        cb = self._callbacks.get(tid, (None, None))[0]
        if cb:
            try:
                cb(result)
            except Exception:  # noqa: BLE001
                log.exception("Error en callback de tarea")

    def _on_failed(self, tid: int, error: str):
        info = self.tasks.get(tid)
        if not info:
            return
        self._finish(info, "failed", error)
        cb = self._callbacks.get(tid, (None, None))[1]
        if cb:
            try:
                cb(error)
            except Exception:  # noqa: BLE001
                log.exception("Error en callback de tarea")

    def _on_cancelled(self, tid: int):
        info = self.tasks.get(tid)
        if info:
            self._finish(info, "cancelled", "Cancelada por el usuario")
