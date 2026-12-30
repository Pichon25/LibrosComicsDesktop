"""ComicInfo.xml (esquema de ComicRack / The Anansi Project): lectura, fusión y escritura en CBZ.

Al escribir se parte del documento existente: los elementos que la aplicación no conoce se conservan y un
valor vacío nunca borra uno que ya estaba.
"""
from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from app.database.models import Work, fmt_num
from app.formats.archives import ArchiveError, open_zip

# Orden de los elementos en el esquema 2.x
ORDER = ["Title", "Series", "Number", "Count", "Volume", "AlternateSeries", "AlternateNumber", "AlternateCount",
         "Summary", "Notes", "Year", "Month", "Day", "Writer", "Penciller", "Inker", "Colorist", "Letterer",
         "CoverArtist", "Editor", "Translator", "Publisher", "Imprint", "Genre", "Tags", "Web", "PageCount",
         "LanguageISO", "Format", "BlackAndWhite", "Manga", "Characters", "Teams", "Locations", "ScanInformation",
         "StoryArc", "StoryArcNumber", "SeriesGroup", "AgeRating", "Pages", "CommunityRating",
         "MainCharacterOrTeam", "Review", "GTIN"]
ROLE_TAGS = {"writer": "Writer", "artist": "Penciller", "inker": "Inker", "colorist": "Colorist",
             "letterer": "Letterer", "cover_artist": "CoverArtist", "editor": "Editor", "translator": "Translator"}
FORM_WORDS = {"integral": "integral", "graphic novel": "graphic_novel", "omnibus": "integral", "one-shot": "oneshot",
              "one shot": "oneshot", "tpb": "volume", "trade paperback": "volume"}
FORM_OUT = {"integral": "Integral", "graphic_novel": "Graphic Novel", "oneshot": "One-Shot", "volume": "TPB"}


def _num(s: str | None) -> float | None:
    try:
        n = float((s or "").replace(",", ".").strip())
        return n if n >= 0 else None          # -1 significa «sin dato» en ComicRack
    except ValueError:
        return None


def split_names(s: str | None) -> list[str]:
    return [n.strip() for n in (s or "").replace(";", ",").split(",") if n.strip()]


def parse(data: bytes) -> dict:
    """Metadatos en los mismos nombres que usa ``Work``; sólo aparecen los campos con valor."""
    if b"<!ENTITY" in data[:4096]:
        raise ArchiveError("ComicInfo.xml contiene entidades no permitidas.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ArchiveError(f"ComicInfo.xml no es válido: {exc}") from exc
    v = {c.tag.split("}")[-1]: (c.text or "").strip() for c in root if len(c) == 0}
    out: dict = {"title": v.get("Title"), "series": v.get("Series"), "description": v.get("Summary"),
                 "publisher": v.get("Publisher"), "language": (v.get("LanguageISO") or "").split("-")[0].lower(),
                 "source_url": v.get("Web"), "isbn": v.get("GTIN"), "arc": v.get("StoryArc"),
                 "saga": v.get("SeriesGroup"), "number": _num(v.get("Number")), "count": _num(v.get("Count"))}
    vol = _num(v.get("Volume"))
    if vol is not None and vol < 1000:        # muchos editores ponen el año de la serie en Volume
        out["volume"] = vol
    y, m, d = (_num(v.get(k)) for k in ("Year", "Month", "Day"))
    if y and y >= 1000:
        out["pub_date"] = f"{int(y):04d}" + (f"-{int(m):02d}" + (f"-{int(d):02d}" if d else "") if m else "")
    people = [(role, n) for role, tag in ROLE_TAGS.items() for n in split_names(v.get(tag))]
    out["people"] = list(dict.fromkeys(people))
    out["tags"] = list(dict.fromkeys(split_names(v.get("Genre")) + split_names(v.get("Tags"))))
    if v.get("Manga", "").lower() == "yesandrighttoleft":
        out["direction"] = "rtl"
    out["form"] = FORM_WORDS.get(v.get("Format", "").lower())
    for pg in root.iter():
        if pg.tag.split("}")[-1] == "Page" and pg.get("Type") == "FrontCover" and (pg.get("Image") or "").isdigit():
            out["cover_index"] = int(pg.get("Image"))
            break
    return {k: x for k, x in out.items() if x not in (None, "", [])}


def fields_from_work(w: Work, page_count: int) -> dict[str, str]:
    """Valores de ComicInfo de una obra de la biblioteca (los vacíos se omiten)."""
    d = (w.pub_date or "").split("-")
    people = {tag: ", ".join(w.by_role(role)) for role, tag in ROLE_TAGS.items()}
    if not people["Writer"]:
        people["Writer"] = ", ".join(w.by_role("author"))
    out = {"Title": w.title, "Series": w.group("series"), "Number": fmt_num(w.number), "Volume": fmt_num(w.volume),
           "Summary": w.description, "Year": d[0] if d[0] else "", "Month": str(int(d[1])) if len(d) > 1 else "",
           "Day": str(int(d[2])) if len(d) > 2 else "", **people, "Publisher": w.publisher, "Genre": ", ".join(w.tags),
           "Web": w.source_url, "PageCount": str(page_count) if page_count else "", "LanguageISO": w.language,
           "Format": FORM_OUT.get(w.form), "Manga": "YesAndRightToLeft" if w.direction == "rtl" else "",
           "StoryArc": w.group("arc"), "SeriesGroup": w.group("saga"), "GTIN": w.isbn}
    # Un tomo sin número: Number es lo que usan casi todos los lectores para ordenar
    if not out["Number"] and w.volume is not None:
        out["Number"] = fmt_num(w.volume)
    return {k: str(v) for k, v in out.items() if v}


def build(fields: dict[str, str], existing: bytes | None = None, keep_pages: bool = True) -> bytes:
    """Documento con ``fields`` sobre ``existing``. ``keep_pages=False`` descarta la lista de páginas (cuando las
    páginas cambian, sus índices dejan de ser válidos)."""
    root = None
    if existing:
        try:
            root = ET.fromstring(existing)
        except ET.ParseError:
            root = None                       # un ComicInfo ilegible se sustituye por uno correcto
    if root is None:
        root = ET.Element("ComicInfo")
    by_name = {c.tag.split("}")[-1]: c for c in root}
    for tag, value in fields.items():
        if not value:
            continue
        el = by_name.get(tag)
        if el is None:
            el = by_name[tag] = ET.SubElement(root, tag)
        el.text = value
    if not keep_pages and "Pages" in by_name:
        root.remove(by_name.pop("Pages"))
    rank = {n: i for i, n in enumerate(ORDER)}
    root[:] = sorted(root, key=lambda c: rank.get(c.tag.split("}")[-1], len(ORDER)))
    ET.indent(root)
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="utf-8")


def write_into_cbz(path: str | Path, fields: dict[str, str]) -> None:
    """Actualiza ComicInfo.xml dentro de un CBZ existente.

    Se escribe un archivo nuevo al lado, se comprueba que todas las demás entradas son idénticas (nombre,
    tamaño y CRC) y sólo entonces sustituye al anterior. Las imágenes no se recomprimen.
    """
    from app.utils.pages import close_archives
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    try:
        with open_zip(path) as zin, zipfile.ZipFile(tmp, "w") as zout:
            infos = zin.infolist()
            old = next((i for i in infos if i.filename.lower() == "comicinfo.xml"), None)
            xml = build(fields, zin.read(old) if old else None)
            for i in infos:
                if i is old:
                    continue
                with zin.open(i) as src:
                    new = zipfile.ZipInfo(i.filename, i.date_time)
                    new.compress_type, new.external_attr, new.file_size = i.compress_type, i.external_attr, i.file_size
                    with zout.open(new, "w") as dst:
                        shutil.copyfileobj(src, dst, 1 << 20)
            zout.writestr("ComicInfo.xml", xml, compress_type=zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(tmp) as z:
            before = [(i.filename, i.file_size, i.CRC) for i in infos if i is not old]
            after = [(i.filename, i.file_size, i.CRC) for i in z.infolist() if i.filename != "ComicInfo.xml"]
            if before != after or z.testzip():
                raise ArchiveError("La comprobación del archivo nuevo ha fallado; el original no se ha modificado.")
        close_archives(path)
        os.replace(tmp, path)
    except zipfile.BadZipFile as exc:
        raise ArchiveError(f"El CBZ está dañado y no se ha modificado: {exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)
