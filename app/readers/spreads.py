"""Reparto de las páginas de un cómic en vistas de una o dos páginas."""
from __future__ import annotations

SINGLE, DOUBLE, SMART, STRIP = "single", "double", "smart", "strip"
MODES = {SINGLE: "Una página", DOUBLE: "Doble página", SMART: "Doble inteligente", STRIP: "Tira vertical"}
WIDE = 1.1               # ancho/alto a partir del cual una página ya es doble (viñeta a doble página)
MISMATCH = 0.12          # diferencia de proporción que delata páginas de distinto origen
MIN_VIEW = 1.15          # la vista debe ser apaisada para que dos páginas se lean mejor que una


def _ratio(size: tuple[int, int]) -> float:
    return size[0] / size[1] if size[0] and size[1] else 0.0


def build(sizes: list[tuple[int, int]], mode: str = SINGLE, cover_alone: bool = True,
          view_ratio: float = 1.6) -> list[tuple[int, ...]]:
    """Lista de vistas; cada una es una tupla de índices en orden de lectura.

    * Las páginas apaisadas van siempre solas: ya son dobles.
    * ``double`` une el resto de dos en dos, empezando tras la portada si ``cover_alone``.
    * ``smart`` además no une páginas de proporciones distintas ni si la ventana es estrecha, porque saldrían
      demasiado pequeñas para leerlas.
    """
    n = len(sizes)
    if mode not in (DOUBLE, SMART) or mode == SMART and view_ratio < MIN_VIEW:
        return [(i,) for i in range(n)]
    out: list[tuple[int, ...]] = []
    i = 0
    while i < n:
        a = _ratio(sizes[i])
        if i == 0 and cover_alone or a > WIDE or i == n - 1:
            out.append((i,))
            i += 1
            continue
        b = _ratio(sizes[i + 1])
        if b > WIDE or mode == SMART and a and b and abs(a - b) / max(a, b) > MISMATCH:
            out.append((i,))
            i += 1
        else:
            out.append((i, i + 1))
            i += 2
    return out


def index_of(spreads: list[tuple[int, ...]], page: int) -> int:
    return next((k for k, s in enumerate(spreads) if page in s), 0)
