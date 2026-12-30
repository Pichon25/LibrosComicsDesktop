"""Genera docs/FUENTES_INVESTIGADAS.md a partir de app/sources/directory.py."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.sources.directory import CHECKED, DECISIONS, ENTRIES  # noqa: E402


def build() -> str:
    out = [f"# Fuentes investigadas\n\nComprobadas el {CHECKED}. Este archivo se genera con `python tools/fuentes_doc.py`; no lo edites a mano.\n",
           "- **Integrada**: el buscador la consulta.\n- **Sólo enlace externo**: no admite programas; se abre en el navegador.\n"
           "- **Pendiente**: podría integrarse más adelante.\n- **Descartada**: no funciona o su contenido no está autorizado.\n"]
    for k, (name, _s) in DECISIONS.items():
        rows = [e for e in ENTRIES if e.decision == k]
        out.append(f"## {name} ({len(rows)})\n\n| Nombre | Tipo | Contenido | Idiomas | Integración | Condiciones | Estado | Descarga autorizada | Notas |\n|---|---|---|---|---|---|---|---|---|")
        out += ["| " + " | ".join(x.replace("|", "/") for x in (f"[{e.name}]({e.url})", e.kind, e.content, e.languages, e.method, e.terms, e.status, e.download, e.reason)) + " |" for e in rows]
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    (ROOT / "docs" / "FUENTES_INVESTIGADAS.md").write_text(build(), encoding="utf-8", newline="\n")
