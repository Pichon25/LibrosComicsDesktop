"""Lo común a los lectores: obra abierta, progreso, marcadores, tiempo de lectura y avisos."""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QInputDialog, QLabel, QMenu, QWidget

from app.core.paths import DISPLAY_NAME
from ui.app_icon import app_icon

log = logging.getLogger(__name__)
IDLE = 180          # segundos sin pasar página a partir de los que ya no se cuenta como lectura


class ReaderBase(QWidget):
    def __init__(self, ui, work, file, size=(1180, 900)):
        super().__init__()
        self.ui, self.ctx, self.work, self.file = ui, ui.ctx, work, file
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(f"{work.title} — {DISPLAY_NAME}")
        self.setWindowIcon(app_icon())
        self.setFocusPolicy(Qt.StrongFocus)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(size[0], area.width() - 80), min(size[1], area.height() - 60))
        self._started = self._last = time.time()
        self._seconds, self._from = 0.0, work.fraction
        self._save_timer = QTimer(self, singleShot=True, interval=800)
        self._save_timer.timeout.connect(self.save_progress)
        self.toast = QLabel(self)
        self.toast.setObjectName("ReaderToast")
        self.toast.hide()
        self._toast_timer = QTimer(self, singleShot=True, interval=2600)
        self._toast_timer.timeout.connect(self.toast.hide)

    # Cada lector define su posición
    def locator(self) -> dict:
        raise NotImplementedError

    def fraction(self) -> float:
        raise NotImplementedError

    def go(self, locator: dict) -> None:
        raise NotImplementedError

    def place(self) -> str:
        """Descripción corta de la posición actual, para los marcadores."""
        raise NotImplementedError

    def ready(self) -> bool:
        return True

    # ------------------------------------------------------------------ progreso
    def moved(self) -> None:
        now = time.time()
        self._seconds += min(IDLE, now - self._last)
        self._last = now
        self._save_timer.start()

    def save_progress(self) -> None:
        if not self.ready():
            return
        f = self.fraction()
        try:
            self.ctx.reading.save(self.work.id, self.file.id, self.locator(), f, finished=f >= 0.9995)
            self.ui.progressChanged.emit()
        except Exception:  # noqa: BLE001
            log.exception("No se pudo guardar el progreso")

    # ------------------------------------------------------------------ marcadores
    def add_bookmark(self) -> None:
        name, ok = QInputDialog.getText(self, "Nuevo marcador", "Nombre del marcador:", text=self.place())
        if ok:
            self.ctx.reading.add_bookmark(self.work.id, self.file.id, self.locator(), name.strip() or self.place())
            self.show_toast("Marcador guardado")

    def bookmarks_menu(self, anchor) -> QMenu:
        m = QMenu(self)
        m.addAction("Añadir marcador aquí…  (B)", self.add_bookmark)
        rows = self.ctx.reading.bookmarks(self.work.id)
        if rows:
            m.addSeparator()
            for r in rows:
                m.addAction(r["label"], lambda loc=r["locator"]: self.go(loc))
            sub = m.addMenu("Quitar un marcador")
            for r in rows:
                sub.addAction(r["label"], lambda i=r["id"]: (self.ctx.reading.remove_bookmark(i), self.show_toast("Marcador quitado")))
        return m

    def show_bookmarks(self, anchor) -> None:
        self.bookmarks_menu(anchor).exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    # ------------------------------------------------------------------ ventana
    def neighbour(self, step: int):
        """Obra anterior o siguiente de la misma serie (o, si no hay, de la saga)."""
        for kind in ("series", "saga", "arc"):
            gid = next((g for g, k, _n in self.work.groups if k == kind), None)
            if gid is None:
                continue
            works = [w for w in self.ctx.works.in_group(gid) if w.main_file and w.main_file.exists]
            i = next((i for i, w in enumerate(works) if w.id == self.work.id), None)
            if i is not None and 0 <= i + step < len(works):
                return works[i + step]
        return None

    def open_neighbour(self, step: int) -> None:
        w = self.neighbour(step)
        if w is None:
            self.show_toast("No hay más obras en esta serie")
            return
        self.ui.readWork.emit(w.id, None)
        self.close()

    def toggle_fullscreen(self) -> None:
        full = not self.isFullScreen()
        self.showFullScreen() if full else self.showNormal()
        self.set_bars(not full)

    def set_bars(self, visible: bool) -> None:
        for b in (self.top, self.bottom):
            b.setVisible(visible)

    def show_toast(self, text: str) -> None:
        self.toast.setText(text)
        self.toast.adjustSize()
        self.toast.move((self.width() - self.toast.width()) // 2, self.height() - self.toast.height() - 74)
        self.toast.show()
        self.toast.raise_()
        self._toast_timer.start()

    def apply_theme(self) -> None:
        """La ventana principal lo llama al cambiar de tema."""

    def closeEvent(self, e):
        self._save_timer.stop()
        self.moved()
        self._save_timer.stop()
        self.save_progress()
        if self.ready():
            self.ctx.reading.log(self.work.id, self._started, self._seconds, self._from, self.fraction())
        super().closeEvent(e)
