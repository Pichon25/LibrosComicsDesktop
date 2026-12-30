"""Colecciones, sagas, arcos y series: lista de agrupaciones y contenido ordenable de cada una."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QPlainTextEdit, QStackedWidget, QVBoxLayout, QWidget)

from app.database.models import GROUP_NAMES, GROUP_PLURALS
from app.services.covers import thumb
from ui.components.cover_grid import CoverGrid
from ui.components.icons import icon
from ui.components.widgets import (CoverLabel, EmptyState, FlowLayout, PageHeader, SegmentBar, button, clear_layout, confirm, error,
                                   label)
from ui.components.work_items import edit_cover, group_item, new_group, work_item, work_menu
from ui.styles.theme import PAGE_MARGINS


class EditGroupDialog(QDialog):
    def __init__(self, ui, group, parent=None):
        super().__init__(parent)
        self.ui, self.group = ui, group
        self.setWindowTitle("Editar agrupación")
        self.resize(460, 360)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.name = QLineEdit(group.name)
        self.kind = QComboBox()
        for k, n in GROUP_NAMES.items():
            self.kind.addItem(n, k)
        self.kind.setCurrentIndex(self.kind.findData(group.kind))
        self.parent_ = QComboBox()
        self.parent_.addItem("Ninguna", None)
        for g in ui.ctx.groups.all():
            if g.id != group.id and g.kind != "series":
                self.parent_.addItem(f"{g.name} ({g.kind_name.lower()})", g.id)
        self.parent_.setCurrentIndex(max(0, self.parent_.findData(group.parent_id)))
        self.desc = QPlainTextEdit(group.description or "")
        f.addRow("Nombre", self.name)
        f.addRow("Tipo", self.kind)
        f.addRow("Dentro de", self.parent_)
        f.addRow("Descripción", self.desc)
        lay.addLayout(f)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("Cancelar", slot=self.reject))
        row.addWidget(button("Guardar", "check", "Primary", self._save))
        lay.addLayout(row)

    def _save(self):
        try:
            self.ui.ctx.groups.update(self.group.id, name=self.name.text(), kind=self.kind.currentData(),
                                      parent_id=self.parent_.currentData(), description=self.desc.toPlainText().strip() or None)
        except ValueError as exc:
            error(self, "Revisa los datos", str(exc))
            return
        self.accept()


class CollectionsPage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx, self.gid = ui, ui.ctx, None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        root.addWidget(self.stack)
        self.stack.addWidget(self._index())
        self.stack.addWidget(self._detail())
        ui.libraryChanged.connect(self._maybe)

    # ------------------------------------------------------------------ lista de agrupaciones
    def _index(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(12)
        head = PageHeader("Colecciones", "Agrupa tus obras como quieras sin mover ningún archivo")
        b = button("Nueva", "plus", "Primary")
        m = QMenu(b)
        for k, n in GROUP_NAMES.items():
            m.addAction(icon("plus"), n, lambda k=k: self._new(k))
        b.setMenu(m)
        head.add(b)
        lay.addWidget(head)
        self.kind = SegmentBar([("", "Todo"), *GROUP_PLURALS.items()])
        self.kind.changed.connect(lambda _k: self.refresh())
        lay.addWidget(self.kind, 0, Qt.AlignLeft)
        self.grid = CoverGrid()
        self.grid.activated_item.connect(lambda it: self.open_group(it.key))
        self.grid.menu_requested.connect(lambda it, pos: self._menu(it.key).exec(pos))
        self.holder = QStackedWidget()
        self.holder.addWidget(self.grid)
        self.holder.addWidget(EmptyState("collections", "Todavía no hay agrupaciones", "Las series se crean solas al importar. Crea "
                                         "colecciones, sagas o arcos con el botón Nueva, o desde el menú de cualquier obra."))
        lay.addWidget(self.holder, 1)
        return w

    def refresh(self):
        kind = self.kind.current()
        groups = self.ctx.groups.all(kind or None)
        self.grid.set_items([group_item(self.ctx, g) for g in groups])
        self.holder.setCurrentIndex(0 if groups else 1)

    def _new(self, kind: str):
        gid = new_group(self.ui, kind)
        if gid:
            self.open_group(gid)

    def _menu(self, gid: int) -> QMenu:
        m = QMenu(self)
        ids = [w.id for w in self.ctx.works.in_group(gid)]
        m.addAction(icon("edit"), "Editar…", lambda: self._edit(gid))
        m.addAction(icon("image"), "Cambiar portada…", lambda: edit_cover(self.ui, group_id=gid))
        if ids:
            m.addAction(icon("export"), "Exportar…", lambda: self.ui.exportWorks.emit(ids))
        m.addSeparator()
        m.addAction(icon("trash"), "Eliminar la agrupación…", lambda: self._delete(gid))
        return m

    # ------------------------------------------------------------------ detalle
    def _detail(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(12)
        lay.addWidget(button("Todas las agrupaciones", "left", "Ghost", self.back), 0, Qt.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(20)
        self.cover = CoverLabel(120, 174, 7)
        head.addWidget(self.cover, 0, Qt.AlignTop)
        col = QVBoxLayout()
        self.d_kind = label("", "Eyebrow")
        self.d_name = label("", "H1", wrap=True)
        self.d_name.setTextFormat(Qt.PlainText)
        self.d_desc = label("", "Muted", wrap=True)
        self.d_desc.setTextFormat(Qt.PlainText)
        self.d_info = label("", "Faint")
        for x in (self.d_kind, self.d_name, self.d_info, self.d_desc):
            col.addWidget(x)
        row = QHBoxLayout()
        self.d_read = button("Leer", "play", "Primary", self._read)
        row.addWidget(self.d_read)
        row.addWidget(button("Añadir obras…", "plus", None, self._add))
        self.d_order = button("Ordenar…", "sort", None, self._reorder)
        row.addWidget(self.d_order)
        self.d_export = button("Exportar…", "export", None, lambda: self.ui.exportWorks.emit([w.id for w in self.works]))
        row.addWidget(self.d_export)
        more = button("Más", "dots", None)
        more.clicked.connect(lambda: self._menu(self.gid).exec(more.mapToGlobal(more.rect().bottomLeft())))
        row.addWidget(more)
        row.addStretch()
        col.addSpacing(4)
        col.addLayout(row)
        col.addStretch()
        head.addLayout(col, 1)
        lay.addLayout(head)
        self.children_ = FlowLayout(8)
        lay.addLayout(self.children_)
        self.d_grid = CoverGrid(multi=True)
        self.d_grid.activated_item.connect(lambda it: self.ui.showWork.emit(it.key) if len(self.d_grid.selected_keys()) == 1 else None)
        self.d_grid.opened.connect(lambda it: self.ui.readWork.emit(it.key, None))
        self.d_grid.menu_requested.connect(self._work_menu)
        lay.addWidget(self.d_grid, 1)
        return w

    def open_group(self, gid: int):
        g = self.ctx.groups.get(gid)
        if g is None:
            self.back()
            return
        self.gid, self.works = gid, self.ctx.works.in_group(gid)
        parent = self.ctx.groups.get(g.parent_id) if g.parent_id else None
        self.d_kind.setText(g.kind_name.upper() + (f"  ·  EN {parent.name.upper()}" if parent else ""))
        self.d_name.setText(g.name)
        self.d_desc.setText(g.description or "")
        self.d_desc.setVisible(bool(g.description))
        self.d_info.setText(f"{g.count} obra{'s' if g.count != 1 else ''} · {g.finished} leída{'s' if g.finished != 1 else ''}")
        self.cover.set_placeholder(g.name, g.kind_name)
        self.cover.set_cover(thumb(self.ctx.library.group_cover(g)))
        subs = self.ctx.groups.children(gid)
        clear_layout(self.children_)
        for s in subs:
            text = f"{s.name} · {s.kind_name}, {s.count} obra{'s' if s.count != 1 else ''}".replace("&", "&&")
            self.children_.addWidget(button(text, "collections", None, lambda _c=False, i=s.id: self.open_group(i)))
        self.d_grid.set_items([work_item(w) for w in self.works])
        for b in (self.d_read, self.d_export):
            b.setEnabled(bool(self.works))
        self.d_order.setEnabled(len(self.works) > 1)
        self.stack.setCurrentIndex(1)

    def back(self):
        self.gid = None
        self.refresh()
        self.stack.setCurrentIndex(0)

    def on_show(self):
        self.open_group(self.gid) if self.gid else self.refresh()

    def _maybe(self):
        if self.isVisible():
            self.on_show()

    # ------------------------------------------------------------------ acciones
    def _read(self):
        w = next((w for w in self.works if w.status == "reading"), None) or \
            next((w for w in self.works if w.status == "unread"), self.works[0])
        self.ui.readWork.emit(w.id, None)

    def _add(self):
        dlg = PickWorksDialog(self.ui, {w.id for w in self.works}, self)
        if dlg.exec() and dlg.ids:
            self.ctx.groups.add(self.gid, dlg.ids)
            self.ui.libraryChanged.emit()

    def _reorder(self):
        dlg = ReorderDialog(self.works, self)
        if dlg.exec():
            self.ctx.groups.reorder(self.gid, dlg.ids())
            self.ui.libraryChanged.emit()

    def _work_menu(self, _it, pos):
        ids = self.d_grid.selected_keys()
        m = work_menu(self.ui, ids, self)
        first = m.actions()[0]
        a = m.addAction(icon("unlink"), "Sacar de esta agrupación")
        a.triggered.connect(lambda: (self.ctx.groups.remove(self.gid, ids), self.ui.libraryChanged.emit()))
        m.insertAction(first, a)
        m.insertSeparator(first)
        m.exec(pos)

    def _edit(self, gid: int):
        if EditGroupDialog(self.ui, self.ctx.groups.get(gid), self).exec():
            self.ui.libraryChanged.emit()

    def _delete(self, gid: int):
        g = self.ctx.groups.get(gid)
        if confirm(self, "Eliminar la agrupación", f"¿Eliminar «{g.name}»? Sus {g.count} obras siguen en la biblioteca.", "Eliminar", True):
            self.ctx.groups.delete(gid)
            self.gid = None
            self.stack.setCurrentIndex(0)
            self.ui.libraryChanged.emit()


class PickWorksDialog(QDialog):
    """Selección de obras de la biblioteca."""

    def __init__(self, ui, exclude: set[int], parent=None, title: str = "Añadir obras"):
        super().__init__(parent)
        self.ids: list[int] = []
        self.setWindowTitle(title)
        self.resize(560, 600)
        lay = QVBoxLayout(self)
        lay.addWidget(label(title, "H2"))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filtrar por título, autor o serie")
        self.filter.setClearButtonEnabled(True)
        lay.addWidget(self.filter)
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        from app.services.library import sort_works
        from app.utils.text import normalize_name
        for w in sort_works([w for w in ui.ctx.works.all() if w.id not in exclude], "number"):
            it = QListWidgetItem(" · ".join(x for x in (w.title, w.numbering, w.authors) if x))
            it.setData(Qt.UserRole, w.id)
            it.setData(Qt.UserRole + 1, normalize_name(f"{w.title} {w.authors} {w.group('series') or ''}"))
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        self.filter.textChanged.connect(lambda t: [self.list.item(i).setHidden(normalize_name(t) not in self.list.item(i).data(Qt.UserRole + 1))
                                                   for i in range(self.list.count())])
        row = QHBoxLayout()
        row.addWidget(button("Seleccionar lo visible", None, "Ghost", self._all))
        row.addStretch()
        row.addWidget(button("Cancelar", slot=self.reject))
        ok = button("Añadir", "check", "Primary", self._ok)
        ok.setEnabled(False)
        self.list.itemSelectionChanged.connect(lambda: ok.setEnabled(bool(self.list.selectedItems())))
        row.addWidget(ok)
        lay.addLayout(row)

    def _all(self):
        for i in range(self.list.count()):
            self.list.item(i).setSelected(not self.list.item(i).isHidden())

    def _ok(self):
        self.ids = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                    if self.list.item(i).isSelected() and not self.list.item(i).isHidden()]
        self.accept()


class ReorderDialog(QDialog):
    def __init__(self, works, parent=None):
        super().__init__(parent)
        self.works = works
        self.setWindowTitle("Orden de lectura")
        self.resize(520, 580)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Orden de lectura", "H2"))
        lay.addWidget(label("Arrastra las obras o usa las flechas. Este orden se respeta al leer y al exportar.", "Muted", wrap=True))
        self.list = QListWidget()
        self.list.setDragDropMode(QListWidget.InternalMove)
        lay.addWidget(self.list, 1)
        self._fill(works)
        row = QHBoxLayout()
        row.addWidget(button("Subir", "up", "Ghost", lambda: self._move(-1)))
        row.addWidget(button("Bajar", "down", "Ghost", lambda: self._move(1)))
        row.addWidget(button("Por número", "sort", "Ghost", lambda: self._fill(sorted(self.works, key=lambda w: w.order_key))))
        row.addStretch()
        row.addWidget(button("Cancelar", slot=self.reject))
        row.addWidget(button("Guardar", "check", "Primary", self.accept))
        lay.addLayout(row)

    def _fill(self, works):
        self.list.clear()
        for w in works:
            it = QListWidgetItem(" · ".join(x for x in (w.title, w.numbering) if x))
            it.setData(Qt.UserRole, w.id)
            self.list.addItem(it)

    def _move(self, step: int):
        r = self.list.currentRow()
        if r >= 0 and 0 <= r + step < self.list.count():
            self.list.insertItem(r + step, self.list.takeItem(r))
            self.list.setCurrentRow(r + step)

    def ids(self) -> list[int]:
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]
