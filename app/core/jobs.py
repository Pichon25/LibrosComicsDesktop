"""Contexto de trabajo independiente de Qt: progreso y cancelación cooperativa.

Los servicios reciben un JobContext; así pueden ejecutarse en segundo plano desde la interfaz
o directamente desde pruebas y scripts.
"""
from __future__ import annotations

import threading
from typing import Callable


class Cancelled(Exception):
    """La tarea fue cancelada por el usuario."""


class JobContext:
    def __init__(self, on_progress: Callable[[int, int, str], None] | None = None):
        self._cancel = threading.Event()
        self._pause = threading.Event()
        self._pause.set()  # set = no pausado
        self._on_progress = on_progress

    def cancel(self) -> None:
        self._cancel.set()
        self._pause.set()

    def pause(self) -> None:
        self._pause.clear()

    def resume(self) -> None:
        self._pause.set()

    @property
    def paused(self) -> bool:
        return not self._pause.is_set()

    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        """Punto de control: espera si está en pausa y lanza Cancelled si se canceló."""
        self._pause.wait()
        if self._cancel.is_set():
            raise Cancelled()

    def child(self, on_progress: Callable[[int, int, str], None] | None) -> "JobContext":
        """Subcontexto que comparte cancelación y pausa pero informa el progreso a otro destino."""
        c = JobContext(on_progress)
        c._cancel = self._cancel
        c._pause = self._pause
        return c

    def progress(self, done: int, total: int, message: str = "") -> None:
        if self._on_progress:
            self._on_progress(done, total, message)


NULL_CONTEXT = JobContext()
