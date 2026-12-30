"""Entidades de la biblioteca."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

BOOK, COMIC = "book", "comic"
MEDIA_NAMES = {BOOK: "Libro", COMIC: "Cómic"}
# Formas por medio: clave -> (medio, nombre)
FORMS = {
    "book": (BOOK, "Libro"), "novel": (BOOK, "Novela"), "essay": (BOOK, "Ensayo"),
    "technical": (BOOK, "Libro técnico"), "poetry": (BOOK, "Poesía"), "omnibus": (BOOK, "Obra completa"),
    "volume": (COMIC, "Tomo"), "issue": (COMIC, "Número"), "integral": (COMIC, "Integral"),
    "graphic_novel": (COMIC, "Novela gráfica"), "oneshot": (COMIC, "Cómic"),
}
STATUS_NAMES = {"unread": "Sin leer", "reading": "Leyendo", "finished": "Leído", "paused": "En pausa"}
GROUP_NAMES = {"series": "Serie", "saga": "Saga", "arc": "Arco argumental", "collection": "Colección"}
GROUP_PLURALS = {"series": "Series", "saga": "Sagas", "arc": "Arcos argumentales", "collection": "Colecciones"}
ROLES = {"author": "Autor", "writer": "Guion", "artist": "Dibujo", "inker": "Tinta", "colorist": "Color",
         "letterer": "Rotulación", "cover_artist": "Portada", "editor": "Edición", "translator": "Traducción"}
DIRECTIONS = {"ltr": "Occidental (izquierda a derecha)", "rtl": "De derecha a izquierda"}
COMIC_FORMATS = ("cbz", "zip", "cbr", "rar", "cb7", "7z", "folder")
READABLE = {"epub", "kepub", "pdf", "txt", *COMIC_FORMATS}


def fmt_num(n: float | None) -> str:
    if n is None:
        return ""
    return str(int(n)) if float(n).is_integer() else f"{n:g}"


@dataclass
class WorkFile:
    id: int
    work_id: int
    path: str
    format: str
    size: int = 0
    mtime: float | None = None
    sha256: str | None = None
    pages: int = 0
    managed: bool = False
    page_order: list[int] | None = None

    @property
    def exists(self) -> bool:
        return Path(self.path).exists()

    @property
    def name(self) -> str:
        return Path(self.path).name


@dataclass
class Work:
    id: int
    media: str
    form: str
    title: str
    sort_title: str = ""
    subtitle: str | None = None
    description: str | None = None
    language: str | None = None
    publisher: str | None = None
    pub_date: str | None = None
    isbn: str | None = None
    volume: float | None = None
    number: float | None = None
    status: str = "unread"
    favorite: bool = False
    direction: str = "ltr"
    cover: str | None = None
    cover_custom: bool = False
    source_id: str | None = None
    source_key: str | None = None
    source_url: str | None = None
    extra: dict = field(default_factory=dict)
    added_at: float = 0
    updated_at: float = 0
    opened_at: float | None = None
    fraction: float = 0.0
    people: list[tuple[str, str]] = field(default_factory=list)     # (rol, nombre)
    tags: list[str] = field(default_factory=list)
    files: list[WorkFile] = field(default_factory=list)
    groups: list[tuple[int, str, str]] = field(default_factory=list)  # (id, tipo, nombre)

    @property
    def is_comic(self) -> bool:
        return self.media == COMIC

    @property
    def form_name(self) -> str:
        return FORMS.get(self.form, (None, MEDIA_NAMES.get(self.media, "")))[1]

    @property
    def year(self) -> str | None:
        return self.pub_date[:4] if self.pub_date else None

    def by_role(self, *roles: str) -> list[str]:
        return list(dict.fromkeys(n for r, n in self.people if r in roles))

    @property
    def authors(self) -> str:
        names = self.by_role("author", "writer") or self.by_role("artist") or [n for _r, n in self.people[:2]]
        return ", ".join(dict.fromkeys(names))

    def group(self, kind: str) -> str | None:
        return next((n for _i, k, n in self.groups if k == kind), None)

    @property
    def numbering(self) -> str:
        if self.form == "integral" and self.volume is not None:
            return f"Integral {fmt_num(self.volume)}"
        if self.number is not None and self.form == "issue":
            return f"N.º {fmt_num(self.number)}"
        if self.volume is not None:
            return f"{'Libro' if self.media == BOOK else 'Vol.'} {fmt_num(self.volume)}"
        return f"N.º {fmt_num(self.number)}" if self.number is not None else ""

    @property
    def order_key(self) -> tuple:
        n = self.volume if self.volume is not None else self.number
        return (self.form == "integral", n is None, n if n is not None else 0, self.number or 0, self.sort_title)

    @property
    def main_file(self) -> WorkFile | None:
        """Archivo preferido para leer: el que existe y mejor se lee en la aplicación."""
        pref = (["cbz", "zip", "folder", "cbr", "rar", "cb7", "7z", "pdf", "epub"] if self.is_comic
                else ["epub", "kepub", "pdf", "txt"])
        files = sorted(self.files, key=lambda f: (not f.exists, pref.index(f.format) if f.format in pref else 99))
        return files[0] if files else None


@dataclass
class Group:
    id: int
    kind: str
    name: str
    description: str | None = None
    cover: str | None = None
    cover_custom: bool = False
    parent_id: int | None = None
    extra: dict = field(default_factory=dict)
    count: int = 0
    finished: int = 0
    media: str = ""          # book | comic | mixed | ""

    @property
    def kind_name(self) -> str:
        return GROUP_NAMES[self.kind]
