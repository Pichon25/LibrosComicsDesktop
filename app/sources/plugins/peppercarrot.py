"""Pepper&Carrot, cómic libre de David Revoy (https://www.peppercarrot.com), licencia CC BY 4.0.

Usa el índice oficial ``0_sources/episodes-v1.json`` y las imágenes publicadas por el autor. Cada episodio se
descarga página a página y se guarda como CBZ con la autoría y la licencia en ComicInfo.xml.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

from app.exporters.cbz import write_cbz
from app.sources.base import (ACCESS_OPEN, CAP_CATALOG, CAP_DOWNLOAD, CAP_VIEW_ONLINE, CT_COMIC, BookFormat, SearchPage,
                              Source, SourceEmpty, SourceWork)
from app.utils.text import normalize_name

BASE = "https://www.peppercarrot.com"
LANGS = {"es": "Español", "en": "Inglés", "fr": "Francés", "ja": "Japonés", "de": "Alemán", "it": "Italiano",
         "pt": "Portugués", "ca": "Catalán"}
PAGE = 24


class PepperCarrot(Source):
    id = "peppercarrot"
    name = "Pepper&Carrot"
    homepage = BASE
    languages = ("es", "en", "fr", "ja", "de", "it", "pt", "ca")
    content_types = (CT_COMIC,)
    capabilities = (CAP_CATALOG, CAP_DOWNLOAD, CAP_VIEW_ONLINE)
    description = "Cómic de fantasía y humor de David Revoy, libre y traducido por su comunidad. Se descarga en CBZ."
    access_method = "Índice oficial de episodios (JSON)"
    terms_note = "Licencia Creative Commons Atribución 4.0. El CBZ incluye autoría y licencia."
    limitations = ("Los títulos del índice están en inglés aunque las páginas estén traducidas.",)

    def _episodes(self) -> list[dict]:
        data = self.http.get_json(f"{BASE}/0_sources/episodes-v1.json", cache_ttl=3600)
        return [e for e in data if isinstance(e, dict) and e.get("pages") and re.match(r"ep\d+", e.get("name", ""))]

    def _to_work(self, e: dict, lang: str) -> SourceWork:
        num, _, name = e["name"].partition("_")
        n = int(num[2:])
        name = name.replace("-", " ").strip()
        cover = e["pages"].get("cover")
        # «es» en el proyecto es español de España; el código de idioma coincide con ISO salvo casos que no se ofrecen
        return SourceWork(
            self.id, f"{lang}:{e['name']}", f"Pepper&Carrot {n:02d}: {name}", None, "David Revoy", language=lang,
            genres=["Fantasía", "Humor"], url=f"{BASE}/{lang}/webcomic/{e['name']}.html",
            cover=f"{BASE}/0_sources/{e['name']}/low-res/{lang}_{cover}" if cover else None,
            extra={"access": ACCESS_OPEN, "content_type": CT_COMIC, "languages": [lang], "series": "Pepper&Carrot",
                   "number": float(n), "form": "issue", "license": "CC BY 4.0", "publisher": "David Revoy",
                   "people": [("writer", "David Revoy"), ("artist", "David Revoy")]})

    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        langs = [l for l in (filters or {}).get("languages") or ["es"] if l in LANGS]
        q = normalize_name(query).split()
        out = [self._to_work(e, l) for l in langs for e in self._episodes() if l in e.get("translated_languages", [])]
        out = [w for w in out if all(t in normalize_name(f"{w.title} {w.author} pepper carrot comic") for t in q)]
        a = (page - 1) * PAGE
        return SearchPage(out[a:a + PAGE], page, a + PAGE < len(out), len(out))

    def _find(self, key: str) -> tuple[dict, str]:
        lang, _, name = key.partition(":")
        e = next((e for e in self._episodes() if e["name"] == name), None)
        if e is None or lang not in e.get("translated_languages", []):
            raise SourceEmpty("Ese episodio no está disponible en este idioma.")
        return e, lang

    @staticmethod
    def _files(e: dict) -> list[str]:
        p = e["pages"]
        nums = sorted((k for k in p if k.isdigit()), key=int)
        return [p[k] for k in ["cover", "title", *nums, "credits"] if p.get(k)]

    def get_work(self, key: str) -> SourceWork:
        e, lang = self._find(key)
        w = self._to_work(e, lang)
        n = len(self._files(e))
        w.description = f"Episodio de {n} páginas. Licencia Creative Commons Atribución 4.0 (David Revoy y colaboradores)."
        w.extra["formats"] = [BookFormat("cbz", f"CBZ ({n} páginas)", key, ".cbz", recommended=True)]
        return w

    def download_format(self, fmt: BookFormat, dest, progress=None, cancel_check=None) -> int:
        e, lang = self._find(fmt.url)
        w = self._to_work(e, lang)
        names = self._files(e)
        with tempfile.TemporaryDirectory(prefix="pepper_") as tmp:
            pages = []
            for i, name in enumerate(names):
                if cancel_check:
                    cancel_check()
                data = self.http.get_bytes(f"{BASE}/0_sources/{e['name']}/low-res/{lang}_{name}", cancel_check=cancel_check)
                p = Path(tmp) / f"{i:04d}{Path(name).suffix.lower()}"
                p.write_bytes(data)
                pages.append(p)
                if progress:
                    progress(i + 1, len(names))
            write_cbz(pages, dest, {"Title": w.title, "Series": "Pepper&Carrot", "Number": f"{w.extra['number']:g}",
                                    "Writer": "David Revoy", "Penciller": "David Revoy", "LanguageISO": lang, "Web": w.url,
                                    "Notes": "Licencia Creative Commons Atribución 4.0 — www.peppercarrot.com"})
        return Path(dest).stat().st_size


SOURCE = PepperCarrot()
