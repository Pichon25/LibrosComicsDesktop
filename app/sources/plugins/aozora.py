"""Aozora Bunko (https://www.aozora.gr.jp), biblioteca japonesa de dominio público.

* Catálogo: ``list_person_all_extended_utf8.zip``, el índice completo que el sitio publica para su reutilización.
  Se descarga una vez y se renueva cada 7 días; la búsqueda es local.
* Sólo se incluyen obras sin derechos vigentes en Japón según el propio catálogo («作品著作権フラグ» = «なし»).
* Texto: el XHTML oficial de cada obra (Shift JIS), convertido a EPUB con sus lecturas (furigana) entre paréntesis.
"""
from __future__ import annotations

import csv
import io
import re
import threading
import time
import zipfile
from pathlib import Path

from app.core import paths
from app.exporters.epub import EpubChapter, EpubMeta, build_epub
from app.sources.base import (ACCESS_PUBLIC, CAP_AUTHOR_SEARCH, CAP_CATALOG, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN,
                              CAP_VIEW_ONLINE, CT_BOOK, BookFormat, SearchPage, Source, SourceEmpty, SourceError,
                              SourceWork)
from app.utils.xhtml import sanitize

BASE = "https://www.aozora.gr.jp"
CATALOG = f"{BASE}/index_pages/list_person_all_extended_utf8.zip"
PAGE = 24


class AozoraBunko(Source):
    id = "aozora"
    name = "Aozora Bunko (青空文庫)"
    homepage = BASE
    languages = ("ja",)
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_VIEW_ONLINE, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN)
    description = "Literatura japonesa de dominio público en su idioma original. Se guarda como EPUB."
    access_method = "Catálogo oficial descargable y XHTML de cada obra"
    terms_note = "Obras sin derechos vigentes en Japón. Se conserva la nota de edición con los nombres de los voluntarios."
    limitations = ("Sólo textos en japonés; se puede buscar en japonés o por el nombre del autor en letras latinas.",
                   "Dominio público en Japón; en otros países depende de la fecha de muerte del autor.",
                   "La primera búsqueda descarga el catálogo (unos 2 MB). Los libros no tienen portada.")
    min_interval = 1.0

    def __init__(self, transport=None, catalog: Path | None = None):
        super().__init__(transport)
        self._path = catalog
        self._rows: dict[str, dict] | None = None
        self._lock = threading.Lock()

    def _catalog(self) -> dict[str, dict]:
        with self._lock:
            if self._rows is not None:
                return self._rows
            p = self._path or paths.CACHE_DIR / "aozora" / "catalogo.zip"
            if not p.exists() or time.time() - p.stat().st_mtime > 7 * 86400:
                try:
                    self.http.download(CATALOG, p)
                except SourceError:
                    if not p.exists():
                        raise
            try:
                with zipfile.ZipFile(p) as zf:
                    text = zf.read(zf.namelist()[0]).decode("utf-8-sig")
            except (zipfile.BadZipFile, IndexError, UnicodeDecodeError) as exc:
                p.unlink(missing_ok=True)
                raise SourceEmpty("El catálogo de Aozora Bunko está dañado; vuelve a intentarlo.") from exc
            rows: dict[str, dict] = {}
            for r in csv.DictReader(io.StringIO(text)):
                if r["作品著作権フラグ"] != "なし" or r["人物著作権フラグ"] != "なし" or not r["XHTML/HTMLファイルURL"].startswith(BASE):
                    continue
                k = r["作品ID"]
                role = "translator" if r["役割フラグ"] == "翻訳者" else "author"
                d = rows.setdefault(k, {"title": r["作品名"], "sub": r["副題"], "kana": r["作品名読み"], "people": [],
                                        "latin": "", "url": r["図書カードURL"], "html": r["XHTML/HTMLファイルURL"],
                                        "date": r["公開日"]})
                d["people"].append((role, f"{r['姓']} {r['名']}".strip()))
                d["latin"] += f" {r['名ローマ字']} {r['姓ローマ字']}"
            self._rows = rows
            return rows

    def _to_work(self, k: str, d: dict) -> SourceWork:
        return SourceWork(self.id, k, d["title"], None, ", ".join(n for r, n in d["people"] if r == "author") or None,
                          language="ja", alt_title=d["sub"] or None, url=d["url"],
                          extra={"access": ACCESS_PUBLIC, "content_type": CT_BOOK, "languages": ["ja"], "people": d["people"],
                                 "publisher": "青空文庫"})

    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        filters = filters or {}
        if filters.get("languages") and "ja" not in filters["languages"]:
            return SearchPage([], page, False, 0)
        terms = query.casefold().split()
        out = []
        for k, d in self._catalog().items():
            who = " ".join(n for _r, n in d["people"]) + d["latin"]
            who += " " + who.replace(" ", "")
            hay = (who if filters.get("field") == "author" else f"{d['title']} {d['sub']} {d['kana']} {who}").casefold()
            if all(t in hay for t in terms):
                out.append((d["date"], k, d))
        out.sort(key=lambda x: x[0], reverse=not terms)
        a = (page - 1) * PAGE
        return SearchPage([self._to_work(k, d) for _dt, k, d in out[a:a + PAGE]], page, a + PAGE < len(out), len(out))

    def get_work(self, key: str) -> SourceWork:
        d = self._catalog().get(key)
        if d is None:
            raise SourceEmpty("La obra no está en el catálogo de Aozora Bunko.")
        w = self._to_work(key, d)
        w.extra["formats"] = [BookFormat("epub", "EPUB", d["html"], ".epub", recommended=True,
                                         note="Compuesto en este equipo a partir del texto oficial")]
        w.extra["source_html"] = d["html"]
        return w

    def download_format(self, fmt: BookFormat, dest, progress=None, cancel_check=None) -> int:
        key = next((k for k, d in self._catalog().items() if d["html"] == fmt.url), None)
        if key is None:
            raise SourceEmpty("La obra no está en el catálogo de Aozora Bunko.")
        w = self._to_work(key, self._catalog()[key])
        page = self.http.get_bytes(fmt.url, cancel_check=cancel_check).decode("cp932", "replace")
        m = re.search(r'<div class="main_text">(.*?)<div class="(?:bibliographical_information|after_text)">', page, re.S)
        if not m:
            raise SourceEmpty("La página de la obra no tiene el formato esperado.")
        notes = page[m.end():]
        notes = notes[:notes.find('<div id="card">')] if '<div id="card">' in notes else notes
        body = re.sub(r"<rp>.*?</rp>", "", m.group(1))
        body = re.sub(r"<rt>(.*?)</rt>", r"（\1）", body, flags=re.S)       # furigana legible en cualquier lector
        images: dict[str, bytes] = {}

        def on_image(src: str, _alt: str) -> str | None:
            url = re.sub(r"[^/]+$", "", fmt.url) + src
            while "/../" in url:
                url = re.sub(r"/[^/]+/\.\./", "/", url, count=1)
            if not url.startswith(BASE):
                return None
            name = f"i{len(images):03d}_{src.rsplit('/', 1)[-1]}"
            images[name] = self.http.get_bytes(url, cancel_check=cancel_check)
            return name

        body = sanitize(body, on_image=on_image)
        chapters = [EpubChapter(w.title, body, images)]
        if notes.strip():
            chapters.append(EpubChapter("底本", sanitize(notes)))
        build_epub(EpubMeta(w.title, w.author, "ja", publisher="青空文庫", source_url=w.url), chapters, dest)
        size = Path(dest).stat().st_size
        if progress:
            progress(size, size)
        return size


SOURCE = AozoraBunko()
