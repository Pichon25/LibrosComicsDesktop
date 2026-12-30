"""Elige el lector adecuado para una obra."""
from __future__ import annotations

from app.database.models import COMIC_FORMATS, READABLE


def pick_file(ctx, work, locator: dict | None = None, file_id: int | None = None):
    """Archivo que se abre: el pedido, el último leído o el principal de la obra."""
    usable = [f for f in work.files if f.exists and f.format in READABLE]
    if not usable:
        if work.files:
            raise FileNotFoundError(f"No se encuentra el archivo:\n{work.files[0].path}\n\nSi lo has movido, vuelve a enlazarlo desde "
                                    "Editar → Archivos.")
        raise FileNotFoundError("Esta obra no tiene archivos.")
    want = file_id or ctx.reading.get(work.id).get("file_id")
    return next((f for f in usable if f.id == want), None) or \
        (work.main_file if work.main_file in usable else usable[0])


def open_reader(ui, work_id: int, locator: dict | None = None, file_id: int | None = None):
    work = ui.ctx.works.get(work_id)
    if work is None:
        raise ValueError("La obra ya no está en la biblioteca.")
    f = pick_file(ui.ctx, work, locator, file_id)
    if f.format in COMIC_FORMATS or f.format == "pdf" and work.is_comic:
        from ui.windows.comic_reader import ComicReader
        return ComicReader(ui, work, f, locator)
    if f.format == "pdf":
        from ui.windows.pdf_reader import PdfReader
        return PdfReader(ui, work, f, locator)
    from ui.windows.book_reader import BookReader
    return BookReader(ui, work, f, locator)
