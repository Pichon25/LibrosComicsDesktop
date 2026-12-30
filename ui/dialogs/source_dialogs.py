"""Configurar una fuente existente y añadir fuentes propias (OPDS, RSS/Atom, índices y carpetas)."""
from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QVBoxLayout)

from app.core.secrets import SecretError
from app.sources.base import CONTENT_TYPES, LANGUAGE_NAMES
from app.sources.declarative import LICENSES, TYPES, build_source, load_spec, validate
from ui.components.bg import run_bg
from ui.components.widgets import Banner, button, error, label

HINTS = {"opds": "Dirección del catálogo OPDS (1.x o 2.0). Lo ofrecen bibliotecas digitales y servidores como Calibre o Kavita.",
         "feed": "Dirección de un canal RSS o Atom que publique libros o cómics.",
         "index": "Un índice propio en JSON o YAML, o un ZIP de metadatos: en la web o en tu equipo. Consulta docs/FUENTES.md.",
         "folder": "Una carpeta de tu equipo (o de red). Sus archivos aparecen en el Buscador global sin importarlos."}


class ConfigDialog(QDialog):
    def __init__(self, ui, source, parent=None):
        super().__init__(parent)
        self.ui, self.source, self.inputs = ui, source, {}
        self.setWindowTitle(f"Configurar {source.name}")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.addWidget(label(source.name, "H2"))
        f = QFormLayout()
        f.setRowWrapPolicy(QFormLayout.WrapAllRows)
        for c in source.config_fields:
            v = source.config.get(c.key)
            if c.kind == "bool":
                w = QCheckBox(c.label)
                w.setChecked(bool(v))
                f.addRow(w)
            elif c.kind == "multi":
                w = QListWidget()
                w.setMaximumHeight(130)
                for k, n in c.choices:
                    it = QListWidgetItem(n)
                    it.setData(Qt.UserRole, k)
                    it.setCheckState(Qt.Checked if k in (v or []) else Qt.Unchecked)
                    w.addItem(it)
                f.addRow(c.label, w)
            else:
                w = QLineEdit(str(v or ""))
                if c.kind == "secret":
                    w.setEchoMode(QLineEdit.Password)
                f.addRow(c.label + (" (obligatorio)" if c.required else ""), w)
            if c.kind == "secret":
                f.addRow(label("Se guarda cifrada en este equipo.", "Faint"))
            if c.help:
                f.addRow(label(c.help, "Faint", wrap=True))
            self.inputs[c.key] = (c, w)
        lay.addLayout(f)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("Cancelar", slot=self.reject))
        row.addWidget(button("Guardar", "check", "Primary", self._save))
        lay.addLayout(row)

    def values(self) -> dict:
        out = {}
        for k, (c, w) in self.inputs.items():
            out[k] = w.isChecked() if c.kind == "bool" else w.text().strip() if c.kind != "multi" else \
                [w.item(i).data(Qt.UserRole) for i in range(w.count()) if w.item(i).checkState() == Qt.Checked]
        return out

    def _save(self):
        v = self.values()
        missing = [c.label for k, (c, _w) in self.inputs.items() if c.required and v[k] in ("", [])]
        if missing:
            error(self, "Falta un dato", f"Rellena: {', '.join(missing)}.")
            return
        try:
            self.ui.ctx.registry.save_config(self.source.id, v)
        except SecretError as exc:
            error(self, "No se pudo guardar la clave", str(exc))
            return
        self.accept()


class AddSourceDialog(QDialog):
    def __init__(self, ui, spec: dict | None = None, parent=None):
        super().__init__(parent)
        self.ui, self.editing = ui, (spec or {}).get("id")
        self.setWindowTitle("Editar fuente" if spec else "Añadir una fuente")
        self.resize(600, 600)
        lay = QVBoxLayout(self)
        lay.addWidget(label(self.windowTitle(), "H2"))
        self.hint = label("", "Muted", wrap=True)
        lay.addWidget(self.hint)
        f = QFormLayout()
        f.setVerticalSpacing(9)
        self.type = QComboBox()
        for k, n in TYPES.items():
            self.type.addItem(n, k)
        self.name, self.url, self.search, self.homepage = (QLineEdit() for _ in range(4))
        self.search.setPlaceholderText("Opcional: https://…?q={searchTerms} (en OPDS suele detectarse solo)")
        self.homepage.setPlaceholderText("Opcional: web oficial")
        where = QHBoxLayout()
        where.addWidget(self.url, 1)
        self.browse = button("Elegir…", "folder", None, self._browse)
        where.addWidget(self.browse)
        self.langs = QListWidget()
        self.langs.setMaximumHeight(104)
        for k, n in LANGUAGE_NAMES.items():
            it = QListWidgetItem(n)
            it.setData(Qt.UserRole, k)
            it.setCheckState(Qt.Checked if k == "es" else Qt.Unchecked)
            self.langs.addItem(it)
        self.ctype = QListWidget()
        self.ctype.setMaximumHeight(104)
        for k, n in CONTENT_TYPES.items():
            it = QListWidgetItem(n)
            it.setData(Qt.UserRole, k)
            it.setCheckState(Qt.Checked if k == "book" else Qt.Unchecked)
            self.ctype.addItem(it)
        self.license = QComboBox()
        for k, n in LICENSES.items():
            self.license.addItem(n, k)
        self.license.setCurrentIndex(self.license.findData("open"))
        self.description = QPlainTextEdit()
        self.description.setMaximumHeight(56)
        f.addRow("Tipo", self.type)
        f.addRow("Nombre", self.name)
        f.addRow("Dirección o ruta", where)
        f.addRow("Búsqueda", self.search)
        f.addRow("Web", self.homepage)
        f.addRow("Idiomas", self.langs)
        f.addRow("Contenido", self.ctype)
        f.addRow("Lo que ofrece", self.license)
        f.addRow("Descripción", self.description)
        self.form = f
        lay.addLayout(f)
        self.result_box = Banner()
        self.result_box.hide()
        lay.addWidget(self.result_box)
        lay.addStretch()
        row = QHBoxLayout()
        row.addWidget(button("Cargar definición…", "file", "Ghost", self._load_file, "Rellenar desde un archivo JSON o YAML"))
        self.test_btn = button("Probar", "refresh", None, self._test)
        row.addWidget(self.test_btn)
        row.addStretch()
        row.addWidget(button("Cancelar", slot=self.reject))
        row.addWidget(button("Guardar", "check", "Primary", self._save))
        lay.addLayout(row)
        self.type.currentIndexChanged.connect(lambda _i: self._type_changed())
        self._type_changed()
        if spec:
            self._fill(spec)

    def _type_changed(self):
        t = self.type.currentData()
        self.hint.setText(HINTS[t])
        self.browse.setVisible(t in ("index", "folder"))
        self.form.setRowVisible(self.search, t in ("opds", "feed"))

    def _browse(self):
        if self.type.currentData() == "folder":
            p = QFileDialog.getExistingDirectory(self, "Carpeta de la fuente")
        else:
            p, _f = QFileDialog.getOpenFileName(self, "Índice", "", "Índices (*.json *.yaml *.yml *.zip)")
        if p:
            self.url.setText(p)

    def _load_file(self):
        p, _f = QFileDialog.getOpenFileName(self, "Definición de fuente", "", "Definiciones (*.json *.yaml *.yml)")
        if p:
            try:
                self._fill(validate(load_spec(p)))
            except Exception as exc:  # noqa: BLE001
                error(self, "Definición no válida", str(exc))

    def _fill(self, s: dict):
        self.type.setCurrentIndex(self.type.findData(s.get("type")))
        self.name.setText(s.get("name", ""))
        self.url.setText(s.get("url") or s.get("path") or "")
        self.search.setText(s.get("search", ""))
        self.homepage.setText(s.get("homepage", ""))
        self.description.setPlainText(s.get("description", ""))
        self.license.setCurrentIndex(max(0, self.license.findData(s.get("license", "open"))))
        for lst, key in ((self.langs, "languages"), (self.ctype, "content_types")):
            for i in range(lst.count()):
                it = lst.item(i)
                it.setCheckState(Qt.Checked if it.data(Qt.UserRole) in s.get(key, []) else Qt.Unchecked)

    def spec(self) -> dict:
        t, loc = self.type.currentData(), self.url.text().strip()
        web = loc.lower().startswith(("http://", "https://"))

        def checked(lst):
            return [lst.item(i).data(Qt.UserRole) for i in range(lst.count()) if lst.item(i).checkState() == Qt.Checked]

        d = {"name": self.name.text().strip(), "type": t, "license": self.license.currentData(), "languages": checked(self.langs),
             "content_types": checked(self.ctype), "description": self.description.toPlainText().strip(), "homepage": self.homepage.text().strip()}
        d["path" if t == "folder" or t == "index" and not web else "url"] = loc
        if t in ("opds", "feed") and self.search.text().strip():
            d["search"] = self.search.text().strip()
        if self.editing:
            d["id"] = self.editing
        return validate({k: v for k, v in d.items() if v})

    def _test(self):
        try:
            src = build_source(self.spec())
        except Exception as exc:  # noqa: BLE001
            self._result(str(exc), False)
            return
        self.test_btn.setEnabled(False)
        self._result("Consultando la fuente…", True)

        def job():
            try:
                return src.search_page("", 1)
            finally:
                src.close()

        run_bg(job, lambda p: self._result(f"Funciona: {len(p.items)} obras en la primera página" +
                                           (f", por ejemplo «{p.items[0].title}»." if p.items else ". El catálogo está vacío."), True),
               lambda e: self._result(e, False))

    def _result(self, text: str, ok: bool):
        self.test_btn.setEnabled(True)
        self.result_box.setObjectName("Banner" if ok else "WarnBanner")
        self.result_box.style().unpolish(self.result_box)
        self.result_box.style().polish(self.result_box)
        self.result_box.text.setTextFormat(Qt.PlainText)
        self.result_box.set_text(text)
        self.result_box.show()

    def _save(self):
        reg = self.ui.ctx.registry
        try:
            spec = self.spec()
            if not self.editing and reg.get(spec["id"]):
                raise ValueError(f"Ya hay una fuente llamada así («{reg.get(spec['id']).name}»). Elige otro nombre.")
            src = build_source(spec)
        except Exception as exc:  # noqa: BLE001
            self._result(str(exc), False)
            return
        self.ui.ctx.source_state.save_user_source(spec["id"], spec["type"], json.loads(json.dumps(spec)))
        if self.editing:
            reg.unregister(self.editing)
        reg.register(src, "usuario")
        self.ui.ctx.apply_network()
        self.accept()
