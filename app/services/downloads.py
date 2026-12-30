"""Descargas autorizadas desde las fuentes: archivo → comprobación → ficha en la biblioteca.

El archivo se guarda en la carpeta de la biblioteca de la aplicación. Cada descarga queda registrada y, si se
interrumpe, se puede reanudar (cuando el servidor lo permite) sin empezar de cero.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from app.core import paths
from app.core.jobs import Cancelled, JobContext
from app.database.models import BOOK, COMIC, FORMS
from app.database.repositories import DownloadRepo
from app.formats.archives import ArchiveError
from app.services.filecheck import check_file
from app.services.importer import Candidate, Importer, format_of
from app.sources.base import CT_BOOK, BookFormat, NotDownloadable, SourceError, SourceWork
from app.sources.registry import SourceRegistry
from app.utils.text import safe_filename

log = logging.getLogger(__name__)


class DownloadManager:
    def __init__(self, repo: DownloadRepo, registry: SourceRegistry, importer: Importer, tasks=None):
        self.repo, self.registry, self.importer, self.tasks = repo, registry, importer, tasks

    # ------------------------------------------------------------------ cola
    def enqueue(self, work: SourceWork, fmt: BookFormat, on_done=None) -> int:
        """Registra la descarga y la inicia en segundo plano."""
        if not work.downloadable:
            raise NotDownloadable("Esta obra no se puede descargar: sólo se consulta en la web oficial.")
        meta = {**self._describe(work), "format": vars(fmt)}
        did = self.repo.add(work.source_id, work.key, work.title, fmt.label, meta)
        self.start(did, on_done)
        return did

    @staticmethod
    def _describe(work: SourceWork) -> dict:
        e = work.extra
        return {"title": work.title, "description": work.description, "author": work.author, "language": work.language,
                "genres": work.genres, "cover": work.cover, "url": work.url,
                "extra": {k: e[k] for k in ("year", "publisher", "isbn", "series", "volume", "number", "form", "people",
                                            "content_type", "license") if e.get(k) not in (None, "", [])}}

    def add_entry(self, work: SourceWork) -> int:
        """Añade la obra a la biblioteca como ficha, sin archivo. Si luego se descarga, el archivo pasa a esta ficha."""
        lib = self.importer
        known = lib.works.by_source(work.source_id, work.key)
        if known:
            return known.id
        m = self._metadata({"source_id": work.source_id, "work_key": work.key, "meta": self._describe(work)})
        media = COMIC if work.extra.get("content_type", CT_BOOK) != CT_BOOK else BOOK
        form = m.pop("form", None)
        if form not in FORMS or FORMS[form][0] != media:
            form = "book" if media == BOOK else "oneshot"
        title, series = m.pop("title"), m.pop("series", None)
        with lib.works.db.tx():
            wid = lib.works.create(media, form, title, **{k: v for k, v in m.items() if v not in (None, "", [])})
            if series:
                lib.groups.set_for_work(wid, "series", [series])
        cover = None
        try:
            if work.cover and Path(work.cover).is_file():
                cover = Path(work.cover)
            elif work.cover:
                cover = self.registry.get(work.source_id).fetch_cover(work)
        except (SourceError, OSError) as exc:
            log.info("Ficha sin portada: %s", exc)
        if cover:
            lib.set_auto_cover(wid, cover)
        return wid

    def start(self, did: int, on_done=None) -> None:
        d = self.repo.get(did)
        if d is None or (self.tasks and self.tasks.by_ref("download", did)):
            return
        self.repo.update(did, status="queued", error=None)
        if self.tasks:
            self.tasks.submit("download", d["title"], lambda ctx: self.run(did, ctx), on_done, ref=did)

    def cancel(self, did: int) -> None:
        t = self.tasks.by_ref("download", did) if self.tasks else None
        if t:
            self.tasks.cancel(t.id)

    def remove(self, did: int) -> None:
        """Quita la entrada del historial y su descarga parcial. Los archivos terminados no se tocan."""
        self.cancel(did)
        d = self.repo.get(did)
        if d and d["status"] != "done":
            self._target(d).with_name(self._target(d).name + ".part").unlink(missing_ok=True)
        self.repo.remove(did)

    @staticmethod
    def _target(d: dict) -> Path:
        return paths.TEMP_DIR / "descargas" / f"{d['id']}{d['meta']['format']['ext']}"

    # ------------------------------------------------------------------ ejecución
    def run(self, did: int, ctx: JobContext) -> int:
        """Descarga, comprueba e importa. Devuelve el id de la obra."""
        d = self.repo.get(did)
        try:
            return self._run(d, ctx)
        except Cancelled:
            self.repo.update(did, status="cancelled")
            raise
        except Exception as exc:
            self.repo.update(did, status="failed", error=str(exc))
            raise

    def _run(self, d: dict, ctx: JobContext) -> int:
        did, m = d["id"], d["meta"]
        src = self.registry.get(d["source_id"])
        if src is None:
            raise SourceError("La fuente de esta descarga ya no está instalada.")
        fmt = BookFormat(**m["format"])
        tmp = self._target(d)
        tmp.parent.mkdir(parents=True, exist_ok=True)
        self.repo.update(did, status="running", error=None)
        ctx.progress(0, 0, "Conectando…")

        def progress(done, total):
            # Los conectores que componen el archivo cuentan páginas o capítulos, no bytes
            unit = "páginas" if (total or 0) < 2000 and done < 2000 else ""
            ctx.progress(done, total or 0, f"{done} de {total} {unit}" if unit else "Descargando…")

        try:
            size = src.download_format(fmt, tmp, progress, ctx.check)
        except SourceError as exc:
            self.registry.report(src.id, str(exc), exc)
            raise
        self.registry.report(src.id, None)
        self.repo.update(did, bytes=size, total=size)
        ctx.check()
        ctx.progress(0, 0, "Comprobando y añadiendo a la biblioteca…")
        try:
            check_file(tmp)
        except ArchiveError:
            tmp.unlink(missing_ok=True)            # no es lo que decía ser: no se conserva
            raise
        media = BOOK if m["extra"].get("content_type", CT_BOOK) == CT_BOOK else COMIC
        kind = format_of(tmp)
        if kind is None:
            raise SourceError("El formato descargado no es compatible.")
        final = self._library_path(m, fmt.ext, media)
        final.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, final)
        try:
            wid, dup = self.importer.import_one(Candidate(final, kind, media), meta=self._metadata(d), ctx=ctx, managed=True)
        except BaseException:
            final.unlink(missing_ok=True)          # archivo dañado o que no es lo que decía ser
            raise
        saved = self.importer.works.by_source(d["source_id"], d["work_key"])
        if saved and saved.id != wid and not saved.files:      # estaba guardada como ficha: el archivo pasa a ella
            self.importer.works.merge(saved.id, wid)
            wid = saved.id
        if dup:
            final.unlink(missing_ok=True)          # ya había una copia idéntica en la biblioteca
        elif not self.importer.works.get(wid).cover and m.get("cover"):
            try:
                w = SourceWork(d["source_id"], d["work_key"], m["title"], cover=m["cover"])
                self.importer.set_auto_cover(wid, src.fetch_cover(w))
            except Exception as exc:  # noqa: BLE001 — la portada es opcional
                log.info("Sin portada para %s: %s", m["title"], exc)
        self.repo.update(did, status="done", work_id=wid)
        return wid

    @staticmethod
    def _metadata(d: dict) -> dict:
        m, e = d["meta"], d["meta"]["extra"]
        people = [tuple(p) for p in e.get("people") or []] or [("author", a.strip()) for a in (m["author"] or "").split(",")
                                                               if a.strip()]
        return {"title": m["title"], "description": m["description"], "language": m["language"], "people": people,
                "tags": m["genres"][:12], "publisher": e.get("publisher"), "pub_date": str(e["year"]) if e.get("year") else None,
                "isbn": e.get("isbn"), "series": e.get("series"), "volume": e.get("volume"), "number": e.get("number"),
                "form": e.get("form"), "source_id": d["source_id"], "source_key": d["work_key"], "source_url": m["url"],
                "extra": {"license": e["license"]} if e.get("license") else {}}

    def _library_path(self, m: dict, ext: str, media: str) -> Path:
        author = (m["author"] or "").split(",")[0].strip()
        folder = self.importer.library_dir / ("Libros" if media == BOOK else "Cómics") / \
            safe_filename(m["extra"].get("series") or author or "Sin autor", 80)
        name = safe_filename(m["title"], 110)
        p, n = folder / f"{name}{ext}", 2
        while p.exists():
            p = folder / f"{name} ({n}){ext}"
            n += 1
        return p
