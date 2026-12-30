"""Detección de duplicados. Sólo informa: nunca borra ni fusiona nada por su cuenta.

* ``exact``    mismo contenido (SHA-256) en obras distintas.
* ``formats``  misma obra y numeración en formatos distintos (EPUB y PDF): se pueden reunir en una ficha.
* ``edition``  misma obra y numeración, o mismo ISBN, con archivos diferentes: otra edición o digitalización.
* ``similar``  nombres casi iguales pero **distinto** tomo o número: no son duplicados; se muestran para revisar
  la numeración sólo si no están ya ordenados dentro de una misma serie.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import combinations

from app.core.jobs import NULL_CONTEXT, JobContext
from app.database.models import COMIC_FORMATS, Work
from app.utils.text import normalize_name

KIND_NAMES = {"exact": "Archivo idéntico", "edition": "Posible edición duplicada",
              "formats": "Misma obra en otro formato", "similar": "Nombres parecidos, distinto volumen"}
_NOISE = re.compile(r"\b(?:vol|volumen|volume|tomo|tome|integral|libro|book|numero|num|n|edicion|edition|ed)\b|[\d.]+")


@dataclass
class Match:
    kind: str
    a: Work
    b: Work
    reasons: list[str]


def _base(title: str) -> str:
    return " ".join(_NOISE.sub(" ", normalize_name(title)).split()) or normalize_name(title)


def _people(w: Work) -> set[str]:
    return {t for r, n in w.people if r in ("author", "writer", "artist") for t in normalize_name(n).split() if len(t) > 2}


def _numbers(w: Work) -> tuple:
    if w.volume is not None or w.number is not None:
        return (w.form == "integral", w.volume, w.number)
    found = re.findall(r"\d+(?:\.\d+)?", normalize_name(w.title))
    return (w.form == "integral", float(found[-1]) if found else None, None)


def _family(w: Work) -> set[str]:
    return {"comic" if f.format in COMIC_FORMATS else "epub" if f.format == "kepub" else f.format for f in w.files}


def compare(a: Work, b: Work) -> Match | None:
    sha = {f.sha256 for f in a.files if f.sha256} & {f.sha256 for f in b.files if f.sha256}
    if sha:
        return Match("exact", a, b, ["El contenido de los archivos es idéntico (mismo hash SHA-256)"])
    if a.media != b.media:
        return None
    if a.isbn and a.isbn == b.isbn:
        reasons = [f"Mismo ISBN ({a.isbn})"]
        return Match("edition" if _family(a) & _family(b) else "formats", a, b, reasons)
    ta, tb = _base(a.title), _base(b.title)
    ratio = 1.0 if ta == tb else SequenceMatcher(None, ta, tb).ratio()
    if ratio < 0.9:
        return None
    pa, pb = _people(a), _people(b)
    if pa and pb and not pa & pb:
        return None                                    # mismo título, autores distintos: obras diferentes
    if a.language and b.language and a.language != b.language and ratio < 1:
        return None
    na, nb = _numbers(a), _numbers(b)
    sa, sb = a.group("series"), b.group("series")
    if na != nb:
        if sa and sb:
            return None                                # ya están numeradas dentro de sus series
        return Match("similar", a, b, [f"Título parecido, pero numeración distinta: {a.numbering or 'sin número'} y "
                                       f"{b.numbering or 'sin número'}"])
    if sa and sb and normalize_name(sa) != normalize_name(sb):
        return None
    reasons = ["Mismo título" if ratio == 1 else f"Títulos muy parecidos ({ratio:.0%})"]
    if pa & pb:
        reasons.append("mismo autor")
    if na[1] is not None or na[2] is not None:
        reasons.append("misma numeración")
    if not _family(a) & _family(b):
        return Match("formats", a, b, reasons + ["formatos distintos"])
    s1, s2 = sum(f.size for f in a.files), sum(f.size for f in b.files)
    if s1 and s2 and abs(s1 - s2) < max(s1, s2) * 0.02:
        reasons.append("tamaño casi igual")
    for what, x, y in (("editorial", a.publisher, b.publisher), ("año", a.year, b.year), ("idioma", a.language, b.language)):
        if x and y and x != y:
            reasons.append(f"{what} distinto: {x} / {y}")
    return Match("edition", a, b, reasons)


def find(works: list[Work], ignored: set[tuple[int, int]] = frozenset(), ctx: JobContext = NULL_CONTEXT) -> list[Match]:
    # Sólo se comparan obras que comparten hash, ISBN o el principio del título
    buckets: dict[str, list[Work]] = defaultdict(list)
    for w in works:
        keys = {"t:" + _base(w.title)[:4]} | {"h:" + f.sha256 for f in w.files if f.sha256}
        if w.isbn:
            keys.add("i:" + w.isbn)
        for k in keys:
            buckets[k].append(w)
    out, seen = [], set()
    for i, group in enumerate(buckets.values()):
        ctx.check()
        ctx.progress(i, len(buckets), "Comparando…")
        for a, b in combinations(group, 2):
            key = (min(a.id, b.id), max(a.id, b.id))
            if key in seen or key in ignored:
                continue
            seen.add(key)
            m = compare(a, b)
            if m:
                out.append(m)
    rank = {k: i for i, k in enumerate(KIND_NAMES)}
    return sorted(out, key=lambda m: (rank[m.kind], m.a.sort_title))
