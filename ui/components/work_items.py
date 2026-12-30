"""Tarjetas de obras y agrupaciones, y acciones comunes (menú contextual)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QMenu

from app.database.models import GROUP_NAMES, STATUS_NAMES, Group, Work
from app.services.covers import thumb
from ui.components.cover_grid import GridItem
from ui.components.icons import icon
from ui.components.widgets import ask_text, confirm, open_folder

STATUS_BADGE = {"finished": ("Leído", "ok"), "reading": ("Leyendo", "accent"), "paused": ("En pausa", "muted")}


def work_item(w: Work, subtitle: str | None = None) -> GridItem:
    badge, kind = STATUS_BADGE.get(w.status, ("", "accent"))
    f = w.main_file
    sub = subtitle if subtitle is not None else " · ".join(x for x in (w.numbering, w.authors) if x)
    missing = bool(w.files) and not any(x.exists for x in w.files)
    return GridItem(w.id, w.title, sub, thumb(w.cover), w.fraction, w.favorite, "No se encuentra" if missing else badge,
                    f"{w.title}\n{w.authors}" if w.authors else w.title, f.format.upper().replace("FOLDER", "CARPETA") if f else "",
                    "muted" if missing else kind, w.form_name)


def group_item(ctx, g: Group) -> GridItem:
    n = f"{g.count} obra{'s' if g.count != 1 else ''}"
    return GridItem(g.id, g.name, f"{g.kind_name} · {n}", thumb(ctx.library.group_cover(g)),
                    g.finished / g.count if g.count else 0, kind=g.kind_name)


def pick_group(ui, kinds=("collection", "saga", "arc", "series"), parent=None) -> int | None:
    """Pregunta una agrupación existente o el nombre de una nueva."""
    from ui.dialogs.pick_group import PickGroupDialog
    dlg = PickGroupDialog(ui, kinds, parent or ui.window)
    return dlg.result_id if dlg.exec() else None


def add_to_group(ui, ids: list[int]) -> None:
    gid = pick_group(ui)
    if gid is not None:
        n = ui.ctx.groups.add(gid, ids)
        ui.libraryChanged.emit()
        ui.toast.emit(f"{n} obra(s) añadida(s) a «{ui.ctx.groups.get(gid).name}»" if n else "Ya estaban en esa agrupación")


def remove_works(ui, ids: list[int]) -> bool:
    works = ui.ctx.works.many(ids)
    managed = [f for w in works for f in w.files if f.managed and f.exists]
    what = f"«{works[0].title}»" if len(works) == 1 else f"{len(works)} obras"
    if not confirm(ui.window, "Quitar de la biblioteca", f"¿Quitar {what} de la biblioteca?\n\nSe borran la ficha, los "
                   "marcadores y el progreso. Los archivos no se tocan.", "Quitar", True):
        return False
    delete = bool(managed) and confirm(
        ui.window, "Copias de la aplicación", f"{len(managed)} archivo(s) son copias guardadas por la aplicación en su "
        "carpeta de biblioteca.\n\n¿Borrar también esas copias? Tus archivos originales no se ven afectados.",
        "Borrar las copias", True)
    n = ui.ctx.library.remove(ids, delete)
    ui.libraryChanged.emit()
    ui.toast.emit(f"{what} quitada(s) de la biblioteca" + (f" · {n} copia(s) borrada(s)" if n else ""))
    return True


def convert_cbz(ui, w: Work) -> None:
    dest = ui.ctx.library_dir / "Cómics" / "Convertidos"

    def done(_p):
        ui.libraryChanged.emit()
        ui.toast.emit(f"«{w.title}» convertido a CBZ y añadido a su ficha")

    ui.tasks.submit("convert", f"Convertir a CBZ: {w.title}", lambda ctx: ui.ctx.exporter.convert_to_cbz(w, dest, ctx), done,
                    lambda e: ui.toast.emit(f"No se pudo convertir: {e}"))
    ui.toast.emit("Convirtiendo a CBZ en segundo plano…")


def work_menu(ui, ids: list[int], parent) -> QMenu:
    m = QMenu(parent)
    works = ui.ctx.works.many(ids)
    one = works[0] if len(works) == 1 else None

    def act(menu, text, ic, fn):
        a = menu.addAction(icon(ic), text)
        a.triggered.connect(fn)
        return a

    if one:
        act(m, "Leer", "play", lambda: ui.readWork.emit(one.id, None))
        act(m, "Editar ficha…", "edit", lambda: edit_work(ui, one.id))
        act(m, "Cambiar portada…", "image", lambda: edit_cover(ui, work_id=one.id))
    st = m.addMenu(icon("check"), "Marcar como")
    for k, n in STATUS_NAMES.items():
        def mark(_c=False, k=k):
            ui.ctx.reading.set_status(ids, k)
            ui.libraryChanged.emit()
        st.addAction(n).triggered.connect(mark)

    def fav():
        v = not all(w.favorite for w in works)
        for w in works:
            ui.ctx.works.update(w.id, favorite=v)
        ui.libraryChanged.emit()

    act(m, "Quitar de favoritos" if all(w.favorite for w in works) else "Añadir a favoritos", "star", fav)
    act(m, "Añadir a una agrupación…", "collections", lambda: add_to_group(ui, ids))
    m.addSeparator()
    act(m, "Exportar…", "export", lambda: ui.exportWorks.emit(ids))
    if any(w.is_comic for w in works):
        act(m, "Optimizar para Kobo…", "optimize", lambda: ui.optimizeWorks.emit(ids))
    if one and one.is_comic and one.main_file and one.main_file.exists and not any(f.format == "cbz" for f in one.files):
        act(m, "Convertir a CBZ", "refresh", lambda: convert_cbz(ui, one))
    if one and one.main_file:
        act(m, "Mostrar en la carpeta", "folder", lambda: open_folder(Path(one.main_file.path).parent))
    m.addSeparator()
    act(m, "Quitar de la biblioteca…", "trash", lambda: remove_works(ui, ids))
    return m


def edit_work(ui, work_id: int, parent=None) -> None:
    from ui.dialogs.edit_work import EditWorkDialog
    w = ui.ctx.works.get(work_id)
    if w and EditWorkDialog(ui, w, parent or ui.window).exec():
        ui.libraryChanged.emit()


def edit_cover(ui, work_id: int | None = None, group_id: int | None = None, parent=None) -> bool:
    from ui.dialogs.cover_editor import CoverEditorDialog
    if CoverEditorDialog(ui, work_id, group_id, parent or ui.window).exec():
        ui.libraryChanged.emit()
        return True
    return False


def new_group(ui, kind: str, parent=None) -> int | None:
    name = ask_text(parent or ui.window, f"Nueva: {GROUP_NAMES[kind].lower()}", "Nombre:")
    if not name:
        return None
    gid = ui.ctx.groups.ensure(kind, name)
    ui.libraryChanged.emit()
    return gid
