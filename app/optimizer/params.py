"""Parámetros y perfiles de optimización para E-Ink (referencia: Kobo Clara BW, 1072×1448, 16 grises)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, fields

KOBO_CLARA_BW = (1072, 1448)


@dataclass
class OptimizeParams:
    passthrough: bool = False          # Perfil «Original»: copia sin tocar
    target_width: int = KOBO_CLARA_BW[0]
    target_height: int = KOBO_CLARA_BW[1]
    hires_factor: float = 1.0          # margen extra de resolución para páginas con texto diminuto
    detail_threshold: float = 0.14     # densidad de bordes a partir de la cual se considera «texto diminuto»
    grayscale: str = "auto"            # auto | always | never
    color_pages: str = "keep"          # keep | grayscale  (páginas detectadas como color)
    output_format: str = "auto"        # auto | jpeg | png | webp
    jpeg_quality: int = 85
    color_jpeg_quality: int = 85
    gray_levels: int = 16              # 0 = sin cuantizar; 16 = niveles reales de la pantalla E-Ink
    bw_threshold: int = 0              # 0 = desactivado; >0 binariza páginas «bw» (sólo perfil personalizado)
    sharpen: float = 0.0               # 0..2 intensidad de enfoque tras reducir
    gamma: float = 1.0                 # <1 oscurece medios tonos (útil en E-Ink claro)
    black_point: int = 0               # niveles <= black_point pasan a negro puro (0 = desactivado)
    white_point: int = 255             # niveles >= white_point pasan a blanco puro (limpia ruido del papel)
    autocontrast: bool = False
    crop_margins: bool = False
    crop_tolerance: int = 235          # nivel de gris considerado «blanco»
    crop_max_ratio: float = 0.12       # máximo recorte por lado (conservador)
    detect_double: bool = True
    split_double: str = "none"         # none | split | rotate
    fix_orientation: bool = True       # aplica orientación EXIF
    never_larger: bool = True          # si el resultado pesa más y no hubo cambios geométricos, conserva el original

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "OptimizeParams":
        valid = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in valid})

    def fingerprint(self) -> str:
        return hashlib.sha1(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()[:16]


ORIGINAL = "Original"
BALANCED = "Equilibrado E-Ink"
MAX = "Máxima compresión legible"
CUSTOM = "Personalizado"

BUILTIN_PROFILES: dict[str, OptimizeParams] = {
    ORIGINAL: OptimizeParams(passthrough=True),
    BALANCED: OptimizeParams(
        hires_factor=1.25, grayscale="auto", color_pages="keep", output_format="auto",
        jpeg_quality=85, color_jpeg_quality=85, gray_levels=16, sharpen=0.4, crop_margins=False,
        detect_double=True, split_double="none",
    ),
    MAX: OptimizeParams(
        hires_factor=1.0, grayscale="auto", color_pages="keep", output_format="auto",
        jpeg_quality=72, color_jpeg_quality=75, gray_levels=16, sharpen=0.5, black_point=12, white_point=238,
        crop_margins=False, detect_double=True, split_double="none",
    ),
    CUSTOM: OptimizeParams(
        hires_factor=1.0, grayscale="auto", output_format="auto", jpeg_quality=80, gray_levels=16,
        sharpen=0.5, crop_margins=True, split_double="split",
    ),
}

PROFILE_DESCRIPTIONS = {
    ORIGINAL: "No modifica las imágenes: sólo renumera y empaqueta.",
    BALANCED: "Ajusta a la resolución Kobo, grises en páginas B/N, conserva color. Prioriza legibilidad.",
    MAX: "Compresión agresiva, limpieza de ruido de papel y 16 niveles de gris, protegiendo trazos y texto.",
    CUSTOM: "Todos los parámetros configurables.",
}
