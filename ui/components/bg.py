"""Ejecución ligera en segundo plano para operaciones cortas de la interfaz (vistas previas, estadísticas)."""
from __future__ import annotations

import logging
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger(__name__)
_pool = QThreadPool()
_pool.setMaxThreadCount(2)
_alive: set = set()


class _Sig(QObject):
    ok = Signal(object)
    fail = Signal(str)


class _Run(QRunnable):
    def __init__(self, fn, sig):
        super().__init__()
        self.fn, self.sig = fn, sig

    def run(self):
        try:
            self.sig.ok.emit(self.fn())
        except Exception as exc:  # noqa: BLE001
            log.error("Error en segundo plano:\n%s", traceback.format_exc())
            self.sig.fail.emit(str(exc) or type(exc).__name__)


def run_bg(fn: Callable[[], Any], on_ok: Callable[[Any], None], on_fail: Callable[[str], None] | None = None):
    sig = _Sig()
    _alive.add(sig)

    def _ok(v):
        _alive.discard(sig)
        on_ok(v)

    def _fail(e):
        _alive.discard(sig)
        if on_fail:
            on_fail(e)

    sig.ok.connect(_ok)
    sig.fail.connect(_fail)
    _pool.start(_Run(fn, sig))
