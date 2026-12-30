"""Formulario de edición de parámetros de optimización."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout,
                               QSpinBox, QVBoxLayout, QWidget)

from app.optimizer.params import KOBO_CLARA_BW, OptimizeParams
from ui.components.widgets import button, label


def _combo(items):
    c = QComboBox()
    for text, val in items:
        c.addItem(text, val)
    return c


def _set_combo(c: QComboBox, val):
    i = c.findData(val)
    c.setCurrentIndex(i if i >= 0 else 0)


class ProfileEditor(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        c1 = c2 = QVBoxLayout()
        lay.addLayout(c1)
        self.setMaximumWidth(680)

        g = QGroupBox("Resolución")
        f = QFormLayout(g)
        self.w = QSpinBox(); self.w.setRange(300, 6000)
        self.h = QSpinBox(); self.h.setRange(300, 8000)
        wh = QHBoxLayout()
        wh.addWidget(self.w); wh.addWidget(label("×")); wh.addWidget(self.h)
        wh.addWidget(button("Kobo Clara BW", obj="Ghost", slot=lambda: (self.w.setValue(KOBO_CLARA_BW[0]),
                                                                          self.h.setValue(KOBO_CLARA_BW[1]))))
        f.addRow("Máxima (vertical)", wh)
        self.hires = QDoubleSpinBox(); self.hires.setRange(1.0, 2.0); self.hires.setSingleStep(0.05)
        self.hires.setToolTip("Permite superar la resolución de la Kobo en páginas con texto diminuto (1 = nunca).")
        f.addRow("Extra para texto diminuto", self.hires)
        self.detail = QDoubleSpinBox(); self.detail.setRange(0.02, 0.5); self.detail.setSingleStep(0.01); self.detail.setDecimals(2)
        self.detail.setToolTip("Densidad de bordes a partir de la cual una página se considera con texto diminuto.")
        f.addRow("Umbral de detalle", self.detail)
        c1.addWidget(g)

        g = QGroupBox("Color")
        f = QFormLayout(g)
        self.gray = _combo([("Automático (detectar)", "auto"), ("Siempre grises", "always"), ("Nunca", "never")])
        self.color = _combo([("Conservar color", "keep"), ("Convertir a grises", "grayscale")])
        f.addRow("Escala de grises", self.gray)
        f.addRow("Páginas a color", self.color)
        self.levels = _combo([("16 (niveles reales E-Ink)", 16), ("8", 8), ("4", 4), ("Sin cuantizar", 0)])
        self.levels.setToolTip("Niveles de gris del PNG. La Kobo Clara BW muestra 16 niveles.")
        f.addRow("Niveles de gris (PNG)", self.levels)
        self.bw = QSpinBox(); self.bw.setRange(0, 254)
        self.bw.setToolTip("0 = desactivado. Binariza sólo páginas detectadas como blanco y negro puro.")
        f.addRow("Umbral blanco/negro", self.bw)
        c1.addWidget(g)

        g = QGroupBox("Compresión")
        f = QFormLayout(g)
        self.fmt = _combo([("Automático (JPEG o PNG, el más pequeño)", "auto"), ("JPEG", "jpeg"), ("PNG", "png"),
                           ("WebP (no compatible con todas las Kobo)", "webp")])
        f.addRow("Formato", self.fmt)
        self.q = QSpinBox(); self.q.setRange(30, 100)
        self.qc = QSpinBox(); self.qc.setRange(30, 100)
        f.addRow("Calidad JPEG (grises)", self.q)
        f.addRow("Calidad JPEG (color)", self.qc)
        self.never_larger = QCheckBox("Si no mejora, conservar la imagen original")
        f.addRow(self.never_larger)
        c1.addWidget(g)
        c1.addStretch()

        g = QGroupBox("Tono y nitidez")
        f = QFormLayout(g)
        self.sharp = QDoubleSpinBox(); self.sharp.setRange(0, 2); self.sharp.setSingleStep(0.1)
        self.gamma = QDoubleSpinBox(); self.gamma.setRange(0.5, 2.0); self.gamma.setSingleStep(0.05)
        self.gamma.setToolTip("<1 oscurece los grises medios (útil en E-Ink), >1 los aclara.")
        self.black = QSpinBox(); self.black.setRange(0, 120)
        self.white = QSpinBox(); self.white.setRange(136, 255)
        self.white.setToolTip("Niveles por encima pasan a blanco puro: elimina el ruido del papel escaneado.")
        self.autoc = QCheckBox("Autocontraste en páginas grises")
        f.addRow("Nitidez", self.sharp)
        f.addRow("Gamma", self.gamma)
        f.addRow("Punto negro", self.black)
        f.addRow("Punto blanco", self.white)
        f.addRow(self.autoc)
        c2.addWidget(g)

        g = QGroupBox("Páginas")
        f = QFormLayout(g)
        self.crop = QCheckBox("Recortar márgenes blancos (conservador)")
        self.crop_tol = QSpinBox(); self.crop_tol.setRange(180, 254)
        self.crop_max = QSpinBox(); self.crop_max.setRange(1, 30); self.crop_max.setSuffix(" %")
        f.addRow(self.crop)
        f.addRow("Nivel considerado blanco", self.crop_tol)
        f.addRow("Recorte máximo por lado", self.crop_max)
        self.double = QCheckBox("Detectar páginas dobles")
        self.split = _combo([("Mantener como están", "none"), ("Dividir en dos (orden de lectura)", "split"),
                             ("Girar 90°", "rotate")])
        f.addRow(self.double)
        f.addRow("Páginas dobles", self.split)
        self.orient = QCheckBox("Corregir orientación (EXIF)")
        f.addRow(self.orient)
        c2.addWidget(g)
        c2.addStretch()

        for w in self._inputs():
            for sig in ("valueChanged", "currentIndexChanged", "toggled"):
                if hasattr(w, sig):
                    getattr(w, sig).connect(lambda *_: self.changed.emit())
                    break

    def _inputs(self):
        return [self.w, self.h, self.hires, self.detail, self.gray, self.color, self.levels, self.bw, self.fmt, self.q,
                self.qc, self.never_larger, self.sharp, self.gamma, self.black, self.white, self.autoc, self.crop,
                self.crop_tol, self.crop_max, self.double, self.split, self.orient]

    def set_params(self, p: OptimizeParams):
        self.blockSignals(True)
        self.w.setValue(p.target_width); self.h.setValue(p.target_height)
        self.hires.setValue(p.hires_factor); self.detail.setValue(p.detail_threshold)
        _set_combo(self.gray, p.grayscale); _set_combo(self.color, p.color_pages)
        _set_combo(self.levels, p.gray_levels); self.bw.setValue(p.bw_threshold)
        _set_combo(self.fmt, p.output_format); self.q.setValue(p.jpeg_quality); self.qc.setValue(p.color_jpeg_quality)
        self.never_larger.setChecked(p.never_larger)
        self.sharp.setValue(p.sharpen); self.gamma.setValue(p.gamma)
        self.black.setValue(p.black_point); self.white.setValue(p.white_point); self.autoc.setChecked(p.autocontrast)
        self.crop.setChecked(p.crop_margins); self.crop_tol.setValue(p.crop_tolerance)
        self.crop_max.setValue(round(p.crop_max_ratio * 100))
        self.double.setChecked(p.detect_double); _set_combo(self.split, p.split_double)
        self.orient.setChecked(p.fix_orientation)
        self.passthrough = p.passthrough
        self.blockSignals(False)

    def params(self) -> OptimizeParams:
        return OptimizeParams(
            passthrough=getattr(self, "passthrough", False), target_width=self.w.value(), target_height=self.h.value(),
            hires_factor=round(self.hires.value(), 2), detail_threshold=round(self.detail.value(), 3),
            grayscale=self.gray.currentData(), color_pages=self.color.currentData(), output_format=self.fmt.currentData(),
            jpeg_quality=self.q.value(), color_jpeg_quality=self.qc.value(), gray_levels=self.levels.currentData(),
            bw_threshold=self.bw.value(), sharpen=round(self.sharp.value(), 2), gamma=round(self.gamma.value(), 2),
            black_point=self.black.value(), white_point=self.white.value(), autocontrast=self.autoc.isChecked(),
            crop_margins=self.crop.isChecked(), crop_tolerance=self.crop_tol.value(),
            crop_max_ratio=self.crop_max.value() / 100, detect_double=self.double.isChecked(),
            split_double=self.split.currentData(), fix_orientation=self.orient.isChecked(),
            never_larger=self.never_larger.isChecked(),
        )

    def set_read_only(self, ro: bool):
        for w in self._inputs():
            w.setEnabled(not ro)
