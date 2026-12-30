"""Exportación, conversión y optimización por lotes.

Primero se calcula un **plan** (carpetas, nombres, formato y avisos de cada archivo) que la interfaz muestra
antes de empezar; después ``run`` lo ejecuta archivo por archivo. Los originales sólo se leen: el destino nunca
puede ser uno de ellos.
"""
from __future__ import annotations

import logging
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.core import paths
from app.core.jobs import NULL_CONTEXT, Cancelled, JobContext
from app.database.models import COMIC_FORMATS, Work, WorkFile, fmt_num
from app.database.repositories import OutputRepo, ProfileRepo
from app.exporters.book_convert import book_to_pdf, txt_to_epub
from app.exporters.cbz import write_cbz
from app.exporters.epub import to_kepub, validate_epub
from app.exporters.image_pdf import build_image_pdf
from app.exporters.pdf import PdfOptions, inspect_pdf
from app.formats import comicinfo, epubmeta
from app.formats.archives import ArchiveError
from app.optimizer.documents import optimize_epub_images
from app.optimizer.engine import optimize_image_bytes, process_pages
from app.optimizer.params import BUILTIN_PROFILES, ORIGINAL, OptimizeParams
from app.services.library import LibraryService, book_changes
from app.utils.files import dir_size, human_size
from app.utils.naming import export_name
from app.utils.pages import page_size, sidecar
from app.utils.text import safe_filename

log = logging.getLogger(__name__)
COMIC_OUT = {"cbz": "CBZ", "pdf": "PDF", "original": "Archivo original"}
BOOK_OUT = {"epub": "EPUB", "kepub": "KEPUB (Kobo)", "pdf": "PDF", "original": "Archivo original"}
ARRANGE = {"each": "Un archivo por obra", "merge": "Unir en un solo archivo (integral)", "blocks": "Crear tomos de N números"}
FOLDERS = {"auto": "Por saga y serie", "series": "Por serie", "saga": "Por saga", "collection": "Por colección",
           "author": "Por autor", "none": "Todo en una carpeta"}
EXT = {"cbz": ".cbz", "pdf": ".pdf", "epub": ".epub", "kepub": ".kepub.epub"}


@dataclass
class ExportOptions:
    dest: Path
    comic_format: str = "cbz"
    book_format: str = "epub"
    arrange: str = "each"
    block_size: int = 6
    folders: str = "auto"
    root: str = ""                    # carpeta raíz («Mi colección»)
    merge_title: str = ""             # nombre del integral al unir
    profile: str = ORIGINAL           # perfil del optimizador para las páginas de cómic
    optimize_books: bool = False      # adaptar las imágenes de los EPUB
    custom_cover: bool = True         # llevar la portada personalizada al archivo exportado
    on_exists: str = "rename"         # rename | skip | replace
    pdf: PdfOptions = field(default_factory=PdfOptions)


@dataclass
class PlanItem:
    rel: Path
    works: list[Work]
    format: str
    note: str = ""
    error: str = ""


@dataclass
class ExportReport:
    files: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    source_bytes: int = 0
    bytes: int = 0

    def summary(self) -> str:
        s = f"{len(self.files)} archivo(s) · {human_size(self.bytes)}"
        if self.source_bytes and self.bytes < self.source_bytes * 0.98:
            s += f" (antes {human_size(self.source_bytes)})"
        return s + (f" · {len(self.errors)} error(es)" if self.errors else "")


class ExportService:
    def __init__(self, library: LibraryService, outputs: OutputRepo, profiles: ProfileRepo, image_workers=lambda: 3):
        self.library, self.outputs, self.profiles, self.image_workers = library, outputs, profiles, image_workers

    # ------------------------------------------------------------------ perfiles
    def profile_names(self) -> list[str]:
        return [*BUILTIN_PROFILES, *[n for n in self.profiles.custom() if n not in BUILTIN_PROFILES]]

    def profile(self, name: str) -> OptimizeParams:
        saved = self.profiles.custom().get(name)
        if saved:
            return OptimizeParams.from_dict(saved)
        return BUILTIN_PROFILES.get(name, BUILTIN_PROFILES[ORIGINAL])

    # ------------------------------------------------------------------ plan
    @staticmethod
    def _folder(w: Work, how: str) -> Path:
        names = {"none": [], "series": [w.group("series")], "saga": [w.group("saga")], "author": [w.authors],
                 "collection": [w.group("collection")], "auto": [w.group("saga"), w.group("series")]}[how]
        parts = [safe_filename(n, 80) for n in dict.fromkeys(names) if n]
        return Path(*parts) if parts else Path()

    @staticmethod
    def source_file(w: Work, fmt: str) -> WorkFile | None:
        """Archivo de la obra más adecuado como origen para ese formato."""
        pref = (["cbz", "zip", "folder", "cbr", "rar", "cb7", "7z", "pdf"] if w.is_comic
                else ["pdf", "epub", "kepub", "txt"] if fmt == "pdf"
                else ["kepub", "epub", "txt", "pdf"] if fmt == "kepub" else ["epub", "kepub", "txt", "pdf"])
        files = sorted((f for f in w.files if f.exists and f.format in pref), key=lambda f: pref.index(f.format))
        return files[0] if files else None

    def plan(self, works: list[Work], opt: ExportOptions) -> list[PlanItem]:
        if opt.comic_format not in COMIC_OUT or opt.book_format not in BOOK_OUT:
            raise ValueError("Los cómics se exportan a CBZ o PDF, y los libros a EPUB, KEPUB o PDF.")
        root = Path(safe_filename(opt.root, 80)) if opt.root.strip() else Path()
        comics, books = [w for w in works if w.is_comic], [w for w in works if not w.is_comic]
        out: list[PlanItem] = []
        if opt.arrange == "each" or len(comics) < 2:
            out += [self._one(w, opt, root) for w in comics]
        else:
            size = len(comics) if opt.arrange == "merge" else max(1, opt.block_size)
            fmt = "cbz" if opt.comic_format == "original" else opt.comic_format
            blocks = [comics[i:i + size] for i in range(0, len(comics), size)]
            for i, b in enumerate(blocks, 1):
                base = opt.merge_title.strip() or b[0].group("series") or b[0].group("saga") or b[0].title
                name = f"{base} - Integral" if len(blocks) == 1 and "integral" not in base.casefold() else base
                if len(blocks) > 1:
                    name = f"{base} - Tomo {i:02d}{self._range(b)}"
                item = PlanItem(root / self._folder(b[0], opt.folders) / (safe_filename(name) + EXT[fmt]), b, fmt,
                                note=f"{len(b)} obras unidas")
                bad = [w.title for w in b if not self.source_file(w, fmt)]
                if bad:
                    item.error = "No se encuentra el archivo de: " + ", ".join(bad[:3])
                out.append(item)
        for w in books:
            it = self._one(w, opt, root)
            if opt.arrange != "each" and not it.note:
                it.note = "Los libros se exportan siempre por separado"
            out.append(it)
        used: set[str] = set()
        for it in out:                                 # dos obras no pueden acabar en el mismo archivo
            ext = next((e for e in (".kepub.epub", it.rel.suffix) if it.rel.name.endswith(e)), "")
            stem, n = it.rel.name[:len(it.rel.name) - len(ext)], 2
            while str(it.rel).casefold() in used:
                it.rel = it.rel.with_name(f"{stem} ({n}){ext}")
                n += 1
            used.add(str(it.rel).casefold())
        return out

    @staticmethod
    def _range(works: list[Work]) -> str:
        nums = [w.number if w.number is not None else w.volume for w in works]
        if None in nums:
            return ""
        return f" ({fmt_num(nums[0])}-{fmt_num(nums[-1])})" if len(nums) > 1 else f" ({fmt_num(nums[0])})"

    def _one(self, w: Work, opt: ExportOptions, root: Path) -> PlanItem:
        fmt = opt.comic_format if w.is_comic else opt.book_format
        note, src = "", self.source_file(w, fmt)
        name = export_name(w)
        folder = root / self._folder(w, opt.folders)
        if src is None:
            return PlanItem(folder / name, [w], fmt, error="No se encuentra el archivo original." if w.files else
                            "La obra no tiene archivos.")
        if w.is_comic:
            if fmt == "original" and (src.format == "folder" or opt.profile != ORIGINAL):
                fmt, note = "cbz", "Se guarda como CBZ"
            elif src.format == "pdf" and fmt == "cbz":
                note = "Las páginas del PDF se dibujan como imágenes"
        elif src.format == "pdf" and fmt in ("epub", "kepub"):
            fmt, note = "original", "Un PDF no se puede convertir bien a EPUB: se copia el PDF"
        elif src.format == "pdf" and fmt == "pdf":
            fmt = "original"
        elif src.format == "epub" and fmt == "epub":
            note = "Con los metadatos de la ficha"
        ext = (Path(src.path).suffix if src.format != "kepub" else ".kepub.epub") if fmt == "original" else EXT[fmt]
        return PlanItem(folder / (name + ext), [w], fmt, note)

    @staticmethod
    def tree(items: list[PlanItem]) -> str:
        """Vista previa en texto de la estructura de carpetas."""
        node: dict = {}
        for it in items:
            cur = node
            for part in it.rel.parts[:-1]:
                cur = cur.setdefault(part, {})
            cur[it.rel.name] = None
        lines: list[str] = []

        def walk(n: dict, prefix: str):
            keys = sorted(n, key=lambda k: (n[k] is None, k.casefold()))
            for i, k in enumerate(keys):
                last = i == len(keys) - 1
                lines.append(f"{prefix}{'└── ' if last else '├── '}{k}{'/' if n[k] is not None else ''}")
                if n[k] is not None:
                    walk(n[k], prefix + ("    " if last else "│   "))

        walk(node, "")
        return "\n".join(lines)

    # ------------------------------------------------------------------ estimación
    def estimate(self, works: list[Work], profile: str, ctx: JobContext = NULL_CONTEXT, samples: int = 4) -> tuple[int, int]:
        """(bytes actuales, bytes estimados) procesando de verdad unas páginas repartidas de cada cómic."""
        params, src_total, est_total = self.profile(profile), 0, 0
        comics = [w for w in works if w.is_comic]
        for i, w in enumerate(comics):
            ctx.progress(i, len(comics), w.title)
            f = self.source_file(w, "cbz")
            if not f:
                continue
            pages = self.library.pages(f)
            step = max(1, len(pages) // samples)
            before = after = 0
            for p in pages[step // 2::step][:samples]:
                ctx.check()
                data = p.read_bytes()
                outs, _i = optimize_image_bytes(data, params, w.direction == "rtl", None, p.suffix)
                before += len(data)
                after += sum(len(o.data) for o in outs)
            size = sum(page_size(p) for p in pages) or round(before / max(1, min(samples, len(pages))) * len(pages))
            src_total += size
            est_total += round(size * after / before) if before else size
        return src_total, est_total

    # ------------------------------------------------------------------ ejecución
    def run(self, items: list[PlanItem], opt: ExportOptions, ctx: JobContext = NULL_CONTEXT,
            kind: str = "export") -> ExportReport:
        rep = ExportReport()
        dest = Path(opt.dest)
        dest.mkdir(parents=True, exist_ok=True)
        need = sum(f.size for it in items if not it.error for w in it.works for f in [self.source_file(w, it.format)] if f)
        if opt.profile == ORIGINAL and shutil.disk_usage(dest).free < need:
            raise OSError(f"No hay espacio suficiente en el destino: hacen falta unos {human_size(need)}.")
        for i, it in enumerate(items):
            ctx.check()
            ctx.progress(i * 100, len(items) * 100, it.rel.name)
            if it.error:
                rep.errors.append(f"{it.rel.name}: {it.error}")
                continue
            target = dest / it.rel
            sources = {str(Path(f.path).resolve()).casefold() for w in it.works for f in w.files}
            if str(target.resolve()).casefold() in sources:
                rep.errors.append(f"{it.rel.name}: el destino es el archivo original; elige otra carpeta.")
                continue
            if target.exists():
                if opt.on_exists == "skip":
                    rep.notes.append(f"{it.rel.name}: ya existía y se ha dejado como estaba.")
                    continue
                if opt.on_exists == "rename":
                    target = self._free(target)

            def on_page(n, total, i=i, name=target.name):
                ctx.progress(i * 100 + round(100 * n / max(1, total)), len(items) * 100, f"{name} · página {n} de {total}")

            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=paths.TEMP_DIR, prefix="exportar_") as tmp:
                    src_bytes = self._write(it, target, opt, Path(tmp), ctx, on_page)
            except Cancelled:
                raise
            except Exception as exc:  # noqa: BLE001 — un archivo con problemas no detiene el lote
                log.exception("Error al exportar %s", it.rel)
                rep.errors.append(f"{it.rel.name}: {exc}")
                continue
            size = target.stat().st_size
            rep.files.append(target)
            rep.source_bytes += src_bytes
            rep.bytes += size
            self.outputs.add(kind, target.stem, it.format, str(target), size, src_bytes, [w.id for w in it.works], it.note)
        ctx.progress(len(items) * 100, len(items) * 100)
        return rep

    @staticmethod
    def _free(p: Path) -> Path:
        ext = ".kepub.epub" if p.name.endswith(".kepub.epub") else p.suffix
        stem, n = p.name[:len(p.name) - len(ext)], 2
        while (q := p.with_name(f"{stem} ({n}){ext}")).exists():
            n += 1
        return q

    def _custom_cover(self, w: Work, opt: ExportOptions) -> bytes | None:
        return Path(w.cover).read_bytes() if opt.custom_cover and w.cover_custom and w.cover and Path(w.cover).exists() \
            else None

    def _write(self, it: PlanItem, target: Path, opt: ExportOptions, tmp: Path, ctx: JobContext, on_page) -> int:
        w = it.works[0]
        src = self.source_file(w, it.format)
        if src is None:
            raise ArchiveError("No se encuentra el archivo original.")
        if it.format == "original":
            part = target.with_name(target.name + ".part")
            shutil.copyfile(src.path, part)
            part.replace(target)
            return src.size
        if w.is_comic:
            return self._write_comic(it, target, opt, tmp, ctx, on_page)
        cover = self._custom_cover(w, opt)
        if it.format == "pdf":
            library_cover = cover or (Path(w.cover).read_bytes() if w.cover and Path(w.cover).exists() else None)
            book_to_pdf(src.path, w, target, opt.pdf, library_cover)
            if not inspect_pdf(target).pages:
                raise ArchiveError("El PDF generado no tiene páginas.")
            return src.size
        # EPUB y KEPUB: metadatos de la ficha → imágenes (opcional) → marcas de Kobo (KEPUB)
        cur = tmp / "libro.epub"
        if src.format == "txt":
            txt_to_epub(src.path, w, cur, cover)
        else:
            epubmeta.write(src.path, cur, book_changes(w), cover)
        if opt.optimize_books:
            nxt = tmp / "imagenes.epub"
            optimize_epub_images(cur, nxt, ctx=ctx)
            cur = nxt
        ctx.check()
        if it.format == "kepub" and src.format != "kepub":
            nxt = tmp / "libro.kepub.epub"
            to_kepub(cur, nxt)
            cur = nxt
        part = target.with_name(target.name + ".part")
        shutil.copyfile(cur, part)
        part.replace(target)
        return src.size

    def _write_comic(self, it: PlanItem, target: Path, opt: ExportOptions, tmp: Path, ctx: JobContext, on_page) -> int:
        w = it.works[0]
        params, pages, src_bytes, existing = self.profile(opt.profile), [], 0, None
        files = [self.source_file(x, it.format) for x in it.works]
        lists = [self.library.pages(f) for f in files]
        total, done = sum(map(len, lists)), 0
        for k, (x, f, plist) in enumerate(zip(it.works, files, lists)):
            src_bytes += f.size or dir_size(f.path)
            if not params.passthrough:
                sub = ctx.child(lambda d, t, m, base=done: on_page(base + d, total * 2))
                rep = process_pages(plist, tmp / f"{k:04d}", params, x.direction == "rtl", sub, self.image_workers())
                plist = [Path(rep.out_dir) / n for p in rep.pages for n in p.outputs]
            done += len(lists[k])
            cover = self._custom_cover(x, opt)
            if cover and k > 0:                        # en un integral cada portada va delante de su tomo
                cf = tmp / f"portada_{k:04d}.jpg"
                cf.write_bytes(cover)
                plist = [cf, *plist]
            pages += plist
        cover = self._custom_cover(w, opt)
        if len(it.works) == 1:
            fields, existing = comicinfo.fields_from_work(w, 0), sidecar(files[0].path)
        else:
            fields = comicinfo.fields_from_work(w, 0)
            for k in ("Number", "Volume", "GTIN", "Summary"):
                fields.pop(k, None)
            people = {(r, n) for x in it.works for r, n in x.people}
            for role, tag in comicinfo.ROLE_TAGS.items():
                names = sorted(n for r, n in people if r == role)
                if names:
                    fields[tag] = ", ".join(names)
            fields |= {"Title": re.sub(r"\.\w+$", "", target.name), "Format": "Integral",
                       "Notes": "Contiene: " + "; ".join(x.title for x in it.works)}
        if it.format == "pdf":
            build_image_pdf(pages, target, target.stem, w.authors, cover, w.direction == "rtl", ctx, on_page)
        else:
            write_cbz(pages, target, fields, existing, cover, kobo_safe=opt.profile != ORIGINAL, ctx=ctx, on_page=on_page)
        return src_bytes

    # ------------------------------------------------------------------ conversión en la biblioteca
    def convert_to_cbz(self, w: Work, dest_dir: str | Path, ctx: JobContext = NULL_CONTEXT, attach: bool = True) -> Path:
        """Convierte un cómic a CBZ sin recomprimir y, si se pide, lo añade a la misma ficha como otro archivo."""
        opt = ExportOptions(Path(dest_dir), folders="none", custom_cover=False)
        items = self.plan([w], opt)
        rep = self.run(items, opt, ctx, kind="conversion")
        if rep.errors:
            raise ArchiveError(rep.errors[0].split(": ", 1)[-1])
        out = rep.files[0]
        if attach:
            from app.services.importer import sha256
            st = out.stat()
            self.library.works.add_file(w.id, str(out.resolve()), "cbz", size=st.st_size, mtime=st.st_mtime,
                                        sha256=sha256(out), pages=(w.main_file.pages if w.main_file else 0), managed=True)
        return out


__all__ = ["ExportService", "ExportOptions", "PlanItem", "ExportReport", "COMIC_FORMATS", "validate_epub"]
