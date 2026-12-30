"""Edición de la ficha de una obra: datos, personas, agrupaciones y archivos."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QCompleter, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QScrollArea, QTabWidget, QVBoxLayout, QWidget)

from app.database.models import COMIC_FORMATS, DIRECTIONS, FORMS, GROUP_NAMES, ROLES, fmt_num
from app.formats.epubmeta import clean_isbn
from app.sources.base import LANGUAGE_NAMES
from app.utils.files import human_size
from ui.components.widgets import button, confirm, error, info, label, open_folder

BOOK_ROLES = ("author", "translator", "editor", "artist")
COMIC_ROLES = ("writer", "artist", "inker", "colorist", "letterer", "cover_artist", "editor", "translator")


def split_names(text: str, commas: bool = True) -> list[str]:
    """Nombres separados por «;» (o por comas si no hay ningún punto y coma)."""
    sep = ";" if ";" in text or not commas else ","
    return list(dict.fromkeys(" ".join(n.split()) for n in text.split(sep) if n.strip()))


def parse_number(text: str) -> float | None:
    text = text.strip().replace(",", ".")
    if not text:
        return None
    try:
        v = float(text)
    except ValueError as exc:
        raise ValueError(f"«{text}» no es un número válido.") from exc
    if not 0 <= v < 100000:
        raise ValueError("El número de tomo debe ser positivo.")
    return v


class EditWorkDialog(QDialog):
    def __init__(self, ui, work, parent=None):
        super().__init__(parent)
        self.ui, self.ctx, self.work = ui, ui.ctx, work
        self.setWindowTitle(f"Editar: {work.title}")
        self.resize(680, 640)
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.tabs.addTab(self._scroll(self._general()), "Datos")
        self.tabs.addTab(self._scroll(self._people()), "Personas")
        self.tabs.addTab(self._scroll(self._groups()), "Serie y colecciones")
        self.tabs.addTab(self._files(), "Archivos")
        row = QHBoxLayout()
        row.addWidget(button("Recuperar del archivo", "refresh", "Ghost", self._reload,
                             "Rellena los campos con los metadatos que contiene el archivo"))
        row.addStretch()
        row.addWidget(button("Cancelar", slot=self.reject))
        ok = button("Guardar", "check", "Primary", self._save)
        ok.setDefault(True)
        row.addWidget(ok)
        lay.addLayout(row)
        self._load(work)

    @staticmethod
    def _scroll(w: QWidget) -> QScrollArea:
        a = QScrollArea()
        a.setWidgetResizable(True)
        a.setWidget(w)
        return a

    def _form(self):
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(16, 16, 16, 16)
        f.setVerticalSpacing(10)
        return w, f

    def _line(self, values: str | None = None, tip: str = "") -> QLineEdit:
        e = QLineEdit()
        e.setPlaceholderText(tip)
        if values:
            c = QCompleter(self.ctx.works.values(values), e)
            c.setCaseSensitivity(Qt.CaseInsensitive)
            c.setFilterMode(Qt.MatchContains)
            e.setCompleter(c)
        return e

    # ------------------------------------------------------------------ pestañas
    def _general(self) -> QWidget:
        w, f = self._form()
        self.title, self.subtitle = self._line(), self._line()
        self.form = QComboBox()
        for k, (_m, n) in FORMS.items():
            self.form.addItem(n, k)
        self.publisher = self._line("publishers")
        self.date = self._line(tip="2024, 2024-05 o 2024-05-17")
        self.language = QComboBox()
        self.language.setEditable(True)
        self.language.addItem("Sin indicar", "")
        for k, n in LANGUAGE_NAMES.items():
            self.language.addItem(n, k)
        self.isbn = self._line()
        self.volume, self.number = self._line(tip="Tomo"), self._line(tip="Número")
        self.direction = QComboBox()
        for k, n in DIRECTIONS.items():
            self.direction.addItem(n, k)
        self.tags = self._line(tip="Separados por comas")
        self.description = QPlainTextEdit()
        self.description.setMinimumHeight(130)
        f.addRow("Título", self.title)
        f.addRow("Subtítulo", self.subtitle)
        f.addRow("Tipo", self.form)
        nums = QHBoxLayout()
        nums.addWidget(self.volume)
        nums.addWidget(self.number)
        f.addRow("Numeración", nums)
        f.addRow("Editorial", self.publisher)
        f.addRow("Publicación", self.date)
        f.addRow("Idioma", self.language)
        f.addRow("ISBN", self.isbn)
        f.addRow("Géneros", self.tags)
        if self.work.is_comic:
            f.addRow("Lectura", self.direction)
        f.addRow("Descripción", self.description)
        return w

    def _people(self) -> QWidget:
        w, f = self._form()
        f.addRow(label("Varios nombres se separan con punto y coma.", "Muted"))
        self.people = {}
        roles = COMIC_ROLES if self.work.is_comic else BOOK_ROLES
        used = {r for r, _n in self.work.people}
        for r in [*roles, *(r for r in ROLES if r in used and r not in roles)]:
            self.people[r] = self._line("people")
            f.addRow(ROLES[r], self.people[r])
        return w

    def _groups(self) -> QWidget:
        w, f = self._form()
        f.addRow(label("Escribe un nombre nuevo para crear la agrupación. Una obra puede estar en varias, separadas por punto y "
                       "coma. Agrupar no mueve ningún archivo.", "Muted", wrap=True))
        self.groups = {}
        for k, n in GROUP_NAMES.items():
            e = self._line()
            c = QCompleter([g.name for g in self.ctx.groups.all(k)], e)
            c.setCaseSensitivity(Qt.CaseInsensitive)
            c.setFilterMode(Qt.MatchContains)
            e.setCompleter(c)
            self.groups[k] = e
            f.addRow(n, e)
        return w

    def _files(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        self.files = QListWidget()
        self.files.setWordWrap(True)
        lay.addWidget(self.files, 1)
        a, b = QHBoxLayout(), QHBoxLayout()
        self.b_folder = button("Mostrar", "folder", None, lambda: open_folder(Path(self._file().path).parent))
        self.b_find = button("Volver a enlazar…", "link", None, self._relocate, "Indicar dónde está ahora el archivo")
        self.b_order = button("Orden de páginas…", "list", None, self._order)
        for x in (self.b_folder, self.b_find, self.b_order):
            a.addWidget(x)
        a.addStretch()
        self.b_embed = button("Guardar la ficha dentro del archivo…", "edit", None, self._embed)
        self.b_add = button("Añadir otro archivo…", "plus", None, self._add, "Otro formato de la misma obra")
        self.b_remove = button("Desvincular", "unlink", None, self._remove, "Quitar el archivo de la ficha sin borrarlo")
        for x in (self.b_embed, self.b_add, self.b_remove):
            b.addWidget(x)
        b.addStretch()
        lay.addLayout(a)
        lay.addLayout(b)
        self.files.currentRowChanged.connect(lambda _r: self._file_state())
        self._fill_files()
        return w

    # ------------------------------------------------------------------ carga y guardado
    def _load(self, w):
        self.title.setText(w.title)
        self.subtitle.setText(w.subtitle or "")
        self.form.setCurrentIndex(self.form.findData(w.form))
        self.volume.setText(fmt_num(w.volume))
        self.number.setText(fmt_num(w.number))
        self.publisher.setText(w.publisher or "")
        self.date.setText(w.pub_date or "")
        i = self.language.findData(w.language or "")
        self.language.setCurrentIndex(i) if i >= 0 else self.language.setEditText(w.language)
        self.isbn.setText(w.isbn or "")
        self.tags.setText(", ".join(w.tags))
        self.direction.setCurrentIndex(self.direction.findData(w.direction))
        self.description.setPlainText(w.description or "")
        for r, e in self.people.items():
            e.setText("; ".join(w.by_role(r)))
        for k, e in self.groups.items():
            e.setText("; ".join(n for _i, kind, n in w.groups if kind == k))

    def values(self) -> dict:
        """Campos validados para guardar."""
        title = " ".join(self.title.text().split())
        if not title:
            raise ValueError("El título no puede estar vacío.")
        date = self.date.text().strip()
        import re
        if date and not re.fullmatch(r"-?\d{1,4}(-\d{2}(-\d{2})?)?", date):
            raise ValueError("La fecha debe ser un año (2024), un mes (2024-05) o un día (2024-05-17).")
        isbn = self.isbn.text().strip()
        if isbn and not clean_isbn(isbn):
            raise ValueError("El ISBN no es válido: comprueba los dígitos.")
        lang = self.language.currentText().strip()
        code = next((self.language.itemData(i) for i in range(self.language.count()) if self.language.itemText(i) == lang), lang.lower())
        if code and not re.fullmatch(r"[a-z]{2,3}", code):
            raise ValueError("Elige un idioma de la lista o escribe su código (es, en, fr…).")
        people = [(r, n) for r, e in self.people.items() for n in split_names(e.text(), commas=False)]
        out = {"title": title, "subtitle": self.subtitle.text().strip() or None, "form": self.form.currentData(),
               "media": FORMS[self.form.currentData()][0],
               "volume": parse_number(self.volume.text()), "number": parse_number(self.number.text()),
               "publisher": self.publisher.text().strip() or None, "pub_date": date or None, "language": code or None,
               "isbn": clean_isbn(isbn) if isbn else None, "tags": split_names(self.tags.text()), "people": people,
               "description": self.description.toPlainText().strip() or None}
        if self.work.is_comic:
            out["direction"] = self.direction.currentData()
        return out

    def _save(self):
        try:
            v = self.values()
        except ValueError as exc:
            error(self, "Revisa los datos", str(exc))
            return
        with self.ctx.db.tx():
            self.ctx.works.update(self.work.id, **v)
            for k, e in self.groups.items():
                self.ctx.groups.set_for_work(self.work.id, k, split_names(e.text(), commas=False))
        self.accept()

    def _reload(self):
        try:
            d = self.ctx.library.reload_metadata(self.work)
        except Exception as exc:  # noqa: BLE001
            error(self, "Sin metadatos", str(exc))
            return
        for key, w in (("title", self.title), ("subtitle", self.subtitle), ("publisher", self.publisher), ("pub_date", self.date),
                       ("isbn", self.isbn)):
            if d.get(key):
                w.setText(str(d[key]))
        if d.get("description"):
            self.description.setPlainText(d["description"])
        if d.get("tags"):
            self.tags.setText(", ".join(d["tags"]))
        i = self.language.findData(d.get("language"))
        if d.get("language") and i >= 0:
            self.language.setCurrentIndex(i)
        for k, w in (("volume", self.volume), ("number", self.number)):
            if d.get(k) is not None:
                w.setText(fmt_num(d[k]))
        for r, e in self.people.items():
            names = [n for role, n in d.get("people") or [] if role == r]
            if names:
                e.setText("; ".join(names))
        for k, e in self.groups.items():
            if d.get(k):
                e.setText(d[k])
        self.ui.toast.emit("Datos recuperados del archivo. Pulsa Guardar para conservarlos.")

    # ------------------------------------------------------------------ archivos
    def _fill_files(self):
        row = max(0, self.files.currentRow())
        self.work = self.ctx.works.get(self.work.id)
        self.files.clear()
        for f in self.work.files:
            state = "" if f.exists else "   ⚠ no se encuentra"
            own = " · copia de la aplicación" if f.managed else ""
            it = QListWidgetItem(f"{f.format.upper()} · {human_size(f.size)}{own}{state}\n{f.path}")
            it.setData(Qt.UserRole, f.id)
            self.files.addItem(it)
        self.files.setCurrentRow(min(row, self.files.count() - 1))
        self._file_state()

    def _file(self):
        it = self.files.currentItem()
        return next((f for f in self.work.files if f.id == it.data(Qt.UserRole)), None) if it else None

    def _file_state(self):
        f = self._file()
        for b in (self.b_folder, self.b_find, self.b_remove):
            b.setEnabled(f is not None)
        self.b_remove.setEnabled(f is not None and len(self.work.files) > 1)
        self.b_order.setEnabled(bool(f and f.exists and f.format in (*COMIC_FORMATS, "pdf") and self.work.is_comic))
        ok = bool(f and self.ctx.library.can_embed(f))
        self.b_embed.setEnabled(ok)
        self.b_embed.setToolTip("Escribe los metadatos en el archivo (ComicInfo.xml o EPUB), con copia de seguridad" if ok else
                                "Sólo es posible en CBZ y EPUB. Convierte antes el cómic a CBZ.")

    def _relocate(self):
        f = self._file()
        if f.format == "folder":
            p = QFileDialog.getExistingDirectory(self, "¿Dónde está ahora la carpeta?")
        else:
            p, _x = QFileDialog.getOpenFileName(self, "¿Dónde está ahora el archivo?", str(Path(f.path).parent),
                                                f"*{Path(f.path).suffix};;Todos (*)")
        if not p:
            return
        try:
            self.ctx.library.relocate(f, p)
        except Exception as exc:  # noqa: BLE001
            error(self, "No se pudo enlazar", str(exc))
        self._fill_files()

    def _order(self):
        from ui.dialogs.page_order import PageOrderDialog
        try:
            PageOrderDialog(self.ui, self.work, self._file(), self).exec()
        except Exception as exc:  # noqa: BLE001
            error(self, "No se pueden leer las páginas", str(exc))
        self._fill_files()

    def _embed(self):
        f = self._file()
        if not confirm(self, "Guardar la ficha dentro del archivo", f"Se van a escribir los metadatos guardados de la ficha en:\n\n{f.path}\n\n"
                       "Las páginas y el contenido no cambian, y se guarda una copia del original en la carpeta de datos de la "
                       "aplicación.\n\nSi acabas de cambiar algún dato, guarda antes la ficha.", "Escribir"):
            return
        try:
            copy = self.ctx.library.embed_metadata(self.work, f)
        except Exception as exc:  # noqa: BLE001
            error(self, "No se pudo escribir en el archivo", str(exc))
            return
        self._fill_files()
        info(self, "Listo", f"Los metadatos están ahora dentro del archivo.\n\nCopia del original:\n{copy}")

    def _add(self):
        p, _x = QFileDialog.getOpenFileName(self, "Otro archivo de la misma obra", "",
                                            "Libros y cómics (*.epub *.pdf *.txt *.cbz *.cbr *.cb7 *.zip *.rar *.7z)")
        if not p:
            return
        try:
            c = self.ctx.importer.scan([p])[0]
            if c.error:
                raise ValueError(c.error)
            if c.exists_as:
                raise ValueError(f"Ese archivo ya está en la biblioteca, en «{c.exists_as}».")
            _m, pages, _c = self.ctx.importer.read_metadata(c.path.resolve(), c.format, self.work.media)
            fid = self.ctx.works.add_file(self.work.id, str(c.path.resolve()), c.format, size=c.size, pages=pages)
            self.ctx.library.rescan_file(self.ctx.works.file(fid))
        except Exception as exc:  # noqa: BLE001
            error(self, "No se pudo añadir", str(exc))
        self._fill_files()

    def _remove(self):
        if confirm(self, "Desvincular archivo", "El archivo dejará de aparecer en la ficha, pero no se borra del disco.", "Desvincular"):
            self.ctx.works.remove_file(self._file().id)
            self._fill_files()


__all__ = ["EditWorkDialog", "split_names", "parse_number"]
