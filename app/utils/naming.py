"""Interpretación de nombres de archivo de libros y cómics, y nombres limpios para exportar."""
from __future__ import annotations

import re
from pathlib import Path

from app.database.models import COMIC, Work, fmt_num
from app.utils.text import safe_filename

_N = r"(\d+(?:[.,]\d+)?)"
_INTEGRAL = re.compile(rf"\b(?:integral|int[eé]grale|omnibus|[oó]mnibus|edici[oó]n integral|complete collection)\b\.?\s*(?:n[.º°]*\s*)?{_N}?", re.I)
_VOLUME = re.compile(rf"\b(?:volumen|volume|vol|tomo|tome|libro|book|tpb|v|t)\.?\s*{_N}\b", re.I)
_ISSUE = re.compile(rf"(?:\b(?:n[uú]mero|num|n[.º°]+|issue|no\.)\s*|#\s*){_N}", re.I)
_ARC = re.compile(r"\b(?:cap[ií]tulo|chapter|ep(?:isodio|isode)?)\b\.?\s*" + _N, re.I)
_BRACKETS = re.compile(r"[\[({]([^\])}]*)[\])}]")
_YEAR = re.compile(r"\b(1[89]\d\d|20\d\d)\b")
_TRAIL = re.compile(rf"^(.*?\D)\s*{_N}$")
_LEAD = re.compile(rf"^{_N}\s*[-–—._]\s*(.+)$")


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip(" -–—_.,:;#")


def _f(s: str | None) -> float | None:
    return float(s.replace(",", ".")) if s else None


def parse_comic(name: str) -> dict:
    """Serie, tomo/número/integral, título y año a partir del nombre (sin extensión)."""
    out: dict = {"form": "oneshot"}
    for b in _BRACKETS.findall(name):
        m = _YEAR.search(b)
        if m:
            out.setdefault("pub_date", m.group(1))
    base = re.sub(r"\s+", " ", _BRACKETS.sub(" ", name).replace("_", " ")).strip()
    m, form, key = _INTEGRAL.search(base), "integral", "volume"
    if not m:
        m, form = _VOLUME.search(base), "volume"
        # «v»/«t» sueltas sólo valen si no son el principio del nombre («V de Vendetta»)
        if m and m.start() == 0 and not re.match(r"(?i)vol|tom|lib|book", base):
            m = None
    issue = _ISSUE.search(base) or _ARC.search(base)
    if m:
        head, tail, n = base[:m.start()], base[m.end():], _f(m.group(1))
        if issue and issue.start() >= m.end():
            out["number"], form = _f(issue.group(1)), "issue"
            tail = base[issue.end():]
    elif issue:
        head, tail, n, form, key = base[:issue.start()], base[issue.end():], _f(issue.group(1)), "issue", "number"
    else:
        # «Serie 012» o «Serie 012 - Título»: número al final de la primera parte
        first, _sep, rest = base.partition(" - ")
        t = _TRAIL.match(first)
        lead = _LEAD.match(base)
        if t and not _YEAR.fullmatch(t.group(2)):
            head, tail, n, form, key = t.group(1), rest, _f(t.group(2)), "issue", "number"
        elif lead:
            return {**out, "form": "issue", "number": _f(lead.group(1)), "title": _clean(lead.group(2))}
        else:
            return {**out, "title": _clean(base) or name}
    series = _clean(head)
    title = _clean(tail)
    out["form"] = form
    if n is not None:
        out[key] = n
    if form == "issue" and out.get("number") is not None:
        n = out["number"]
    if series:
        out["series"] = series
    word = {"integral": "Integral", "volume": "Volumen", "issue": "Número"}[form]
    out["title"] = title or _clean(f"{series} - {word} {fmt_num(n)}" if series else base) or name
    return out


def parse_book(name: str) -> dict:
    """«Autor - Título», «Saga 02 - Título», «Título (Autor)»…"""
    out: dict = {"form": "book"}
    for b in _BRACKETS.findall(name):
        m = _YEAR.search(b)
        if m:
            out.setdefault("pub_date", m.group(1))
    base = re.sub(r"\s+", " ", _BRACKETS.sub(" ", name).replace("_", " ")).strip()
    parts = [p for p in (_clean(x) for x in re.split(r"\s[-–—]\s", base)) if p]
    vol = [i for i, p in enumerate(parts) if _TRAIL.match(p) and not _YEAR.search(p)]
    if len(parts) >= 2 and vol:
        i = vol[0]
        t = _TRAIL.match(parts[i])
        series = _clean(re.sub(r"(?i)\b(?:libro|vol(?:umen)?|tomo)\.?\s*$", "", t.group(1)))
        if i > 0 and not series:                     # «Saga - Libro 02»
            series, i0 = parts[i - 1], i - 1
        else:
            i0 = i
        out.update(series=series or None, volume=_f(t.group(2)))
        if i0 > 0:
            out["people"] = [("author", person_name(parts[0]))]
        rest = parts[i + 1:]
        out["title"] = " - ".join(rest) if rest else base
    elif len(parts) >= 2:
        out["people"] = [("author", person_name(parts[0]))]
        out["title"] = " - ".join(parts[1:])
    else:
        out["title"] = _clean(base) or name
    return {k: v for k, v in out.items() if v}


def person_name(s: str) -> str:
    """«Cervantes, Miguel de» -> «Miguel de Cervantes»."""
    a, sep, b = s.partition(",")
    return f"{b.strip()} {a.strip()}" if sep and b.strip() and "," not in b else s


# ------------------------------------------------------------------------------------------ exportación
def export_name(w: Work, series: str | None = None, pad: int = 2) -> str:
    """Nombre limpio sin extensión: «Saga A - Volumen 01», «Serie - N.º 003 - Título», «Autor - Título»."""
    series = series or w.group("series") or w.group("saga")

    def z(n: float, width: int) -> str:
        whole, _, dec = fmt_num(n).partition(".")
        return whole.zfill(width) + (f".{dec}" if dec else "")

    if not series:
        a = w.authors
        return safe_filename(f"{a} - {w.title}" if a and not w.is_comic else w.title)
    if w.form == "integral":
        label = "Integral" + (f" {z(w.volume, pad)}" if w.volume is not None else "")
    elif w.volume is not None:
        label = f"{'Volumen' if w.media == COMIC else 'Libro'} {z(w.volume, pad)}"
        if w.number is not None:
            label += f" N.º {z(w.number, max(pad, 3))}"
    elif w.number is not None:
        label = f"N.º {z(w.number, max(pad, 3))}"
    else:
        label = ""
    title = w.title if w.title and not _redundant(w.title, series) else ""
    return safe_filename(" - ".join(x for x in (series, label, title) if x))


def _redundant(title: str, series: str) -> bool:
    """El título no añade nada a «Serie - Volumen N» (p. ej. «Serie vol. 2»)."""
    t = re.sub(r"(?i)\b(?:volumen|volume|vol|tomo|tome|integral|int[eé]grale|n[uú]mero|libro|book|n)\b|[^\w]|\d", "",
               title).casefold()
    s = re.sub(r"[^\w]|\d", "", series).casefold()
    return t in ("", s)


def guess(path: str | Path, comic: bool) -> dict:
    p = Path(path)
    name = p.name if p.is_dir() else re.sub(r"(?i)\.kepub$", "", p.stem)
    return parse_comic(name) if comic else parse_book(name)
