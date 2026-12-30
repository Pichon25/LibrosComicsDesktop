"""Señales compartidas de la interfaz y acceso al contexto de la aplicación."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.core.context import AppContext


class Ui(QObject):
    """Objeto común a todas las páginas: contexto, tareas y avisos entre secciones."""
    libraryChanged = Signal()          # obras, agrupaciones o portadas
    progressChanged = Signal()         # lectura
    settingsChanged = Signal()
    sourcesChanged = Signal()
    toast = Signal(str)
    navigate = Signal(str)             # clave de sección
    showWork = Signal(int)             # ficha en el panel lateral
    readWork = Signal(int, object)     # abrir en el lector; el objeto es un marcador (o None)
    showGroup = Signal(int)            # abrir una agrupación en Colecciones
    exportWorks = Signal(list)         # llevar obras a Exportaciones
    optimizeWorks = Signal(list)       # llevar obras al Optimizador
    showOnline = Signal(object)        # ficha de una obra de una fuente (SourceWork)
    searchLibrary = Signal(str)

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx, self.tasks, self.window = ctx, ctx.tasks, None
        from ui.components.remote_covers import RemoteCovers
        self.covers = RemoteCovers(ctx.registry)

    def get(self, key: str):
        return self.ctx.settings.get(key)

    def set(self, key: str, value) -> None:
        self.ctx.settings.set(key, value)
