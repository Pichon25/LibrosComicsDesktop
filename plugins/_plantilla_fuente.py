"""PLANTILLA de fuente en Python para Libros & Cómics Desktop.

Antes de programar, mira si te basta un archivo JSON o YAML (docs/FUENTES.md): sirve para catálogos OPDS, canales
RSS/Atom, índices propios y carpetas, y no ejecuta código.

Si necesitas un conector:
  1. Copia este archivo en %LOCALAPPDATA%\\LibrosComicsDesktop\\plugins con otro nombre, sin el «_» inicial.
  2. Usa sólo una API pública y documentada cuyas condiciones permitan el acceso de programas. No implementes nada que
     eluda DRM, préstamos, inicios de sesión, muros de pago ni protecciones técnicas.
  3. En la aplicación, abre Fuentes y pulsa «Recargar». La primera vez te pedirá autorizarlo, porque un
     plugin en Python es un programa con tus mismos permisos. Si cambias el archivo, volverá a preguntar.

La aplicación resuelve reintentos, límite de frecuencia, reanudación, validación del archivo e importación.
Declara sólo las capacidades que funcionen de verdad y, en cada obra, su disponibilidad en ``extra["access"]``:
sólo ACCESS_PUBLIC y ACCESS_OPEN se pueden descargar.
"""
from __future__ import annotations

from app.sources.base import (ACCESS_OPEN, CAP_CATALOG, CAP_DOWNLOAD, CT_BOOK, BookFormat, SearchPage, Source,
                              SourceWork)

API = "https://ejemplo.org/api"


class MiFuente(Source):
    id = "mi_fuente"
    name = "Mi fuente"
    homepage = "https://ejemplo.org"
    languages = ("es",)
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_DOWNLOAD)
    description = "Describe aquí la fuente."
    limitations = ("Explica aquí lo que no permite.",)
    terms_note = "Resume aquí sus condiciones de uso."
    kind = "library"                        # library, store, catalog, repository, community o telegram
    search_fields = ()                      # p. ej. ("title", "author", "isbn"): llegan en filters["fields"]
    auth = ""                               # vacío si no necesita cuenta ni clave
    download_terms = "Qué se puede descargar y en qué condiciones."
    probe = "quijote"                       # búsqueda que usa «Comprobar»
    min_interval = 1.0                      # segundos entre peticiones

    def _work(self, d: dict) -> SourceWork:
        formats = [BookFormat("epub", "EPUB", d["epub"], ".epub", size=d.get("size"), recommended=True)]
        return SourceWork(self.id, str(d["id"]), d["title"], d.get("summary"), d.get("author"), language="es",
                          cover=d.get("cover"), url=d.get("web"),
                          extra={"access": ACCESS_OPEN, "formats": formats, "content_type": CT_BOOK})

    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        data = self.http.get_json(f"{API}/libros", params={"q": query, "pagina": page})
        return SearchPage([self._work(d) for d in data["resultados"]], page, bool(data.get("siguiente")), data.get("total"))

    def get_work(self, key: str) -> SourceWork:
        return self._work(self.http.get_json(f"{API}/libros/{key}"))


SOURCE = MiFuente()
