"""Análisis de páginas: color, márgenes, páginas dobles, páginas en blanco, duplicados y detalle."""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

ANALYSIS_MAX = 512  # lado máximo para los análisis rápidos


def _small(img: Image.Image, mode: str) -> np.ndarray:
    im = img.convert(mode)
    if max(im.size) > ANALYSIS_MAX:
        im = im.copy()
        im.thumbnail((ANALYSIS_MAX, ANALYSIS_MAX), Image.Resampling.BILINEAR)
    return np.asarray(im)


def classify_color(img: Image.Image, chroma_threshold: int = 28, color_ratio: float = 0.015) -> str:
    """Devuelve 'color', 'gray' o 'bw'.

    - color: suficientes píxeles con croma real y tonos variados (no un simple viraje sepia).
    - bw: casi todos los píxeles son blancos o negros (dibujo lineal / binario).
    - gray: escala de grises con medios tonos (tramas, degradados).
    """
    if img.mode in ("L", "1", "LA", "I", "I;16"):
        arr = _small(img, "L")
        return _gray_kind(arr)
    rgb = _small(img, "RGB").astype(np.int16)
    chroma = rgb.max(axis=2) - rgb.min(axis=2)
    colorful = chroma > chroma_threshold
    ratio = float(colorful.mean())
    gray = rgb.mean(axis=2).astype(np.uint8)
    if ratio > color_ratio:
        hsv = cv2.cvtColor(rgb.astype(np.uint8), cv2.COLOR_RGB2HSV)
        hues = hsv[..., 0][colorful].astype(np.float64) * (2 * np.pi / 180.0)
        # Dispersión circular del tono: una página virada (sepia) tiene un único tono.
        r = np.hypot(np.cos(hues).mean(), np.sin(hues).mean())
        if r < 0.9 or ratio > 0.35 and float(chroma[colorful].mean()) > 60:
            return "color"
    return _gray_kind(gray)


def _gray_kind(gray: np.ndarray) -> str:
    mid = ((gray > 50) & (gray < 205)).mean()
    return "bw" if mid < 0.05 else "gray"


def content_box(img: Image.Image, tolerance: int = 235, max_ratio: float = 0.12, pad_ratio: float = 0.012):
    """Caja de contenido para recortar márgenes blancos de forma conservadora.

    Ignora motas sueltas (requiere densidad mínima por fila/columna) y nunca recorta más de
    `max_ratio` por lado. Devuelve (left, top, right, bottom) en coordenadas originales o None.
    """
    w, h = img.size
    arr = _small(img, "L")
    sh, sw = arr.shape
    arr = cv2.GaussianBlur(arr, (3, 3), 0)
    dark = arr < tolerance
    rows = dark.mean(axis=1) > 0.004
    cols = dark.mean(axis=0) > 0.004
    if not rows.any() or not cols.any():
        return None  # página en blanco: no se recorta
    top, bottom = int(np.argmax(rows)), int(sh - np.argmax(rows[::-1]))
    left, right = int(np.argmax(cols)), int(sw - np.argmax(cols[::-1]))
    sx, sy = w / sw, h / sh
    pad_x, pad_y = int(w * pad_ratio), int(h * pad_ratio)
    left = max(0, int(left * sx) - pad_x)
    right = min(w, int(right * sx) + pad_x)
    top = max(0, int(top * sy) - pad_y)
    bottom = min(h, int(bottom * sy) + pad_y)
    mx, my = int(w * max_ratio), int(h * max_ratio)
    left, top = min(left, mx), min(top, my)
    right, bottom = max(right, w - mx), max(bottom, h - my)
    if left <= 2 and top <= 2 and right >= w - 2 and bottom >= h - 2:
        return None
    return left, top, right, bottom


def is_blank(img: Image.Image) -> bool:
    arr = _small(img, "L")
    return float(arr.std()) < 3.0 and float(arr.mean()) > 235


def is_double_page(size: tuple[int, int], median_ratio: float | None) -> bool:
    w, h = size
    ratio = w / h
    if ratio < 1.15:
        return False
    # Si el capítulo entero es apaisado (p. ej. tiras horizontales), no se trata como doble.
    return median_ratio is None or median_ratio < 1.0


def detail_density(img: Image.Image) -> float:
    """Proporción de píxeles de borde (Canny) a resolución reducida: alta en páginas con mucho texto fino."""
    arr = _small(img, "L")
    edges = cv2.Canny(arr, 80, 160)
    return float((edges > 0).mean())


def dhash(img: Image.Image, size: int = 8) -> int:
    im = img.convert("L").resize((size + 1, size), Image.Resampling.BILINEAR)
    a = np.asarray(im, dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")
