"""Ejecuta cada clase de pruebas en su propio proceso, en paralelo, y resume el resultado.

Uso:  python tools/run_tests.py [filtro]        LIBROSCOMICS_SKIP_NET=1 omite las que consultan internet
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def units(want: str) -> list[str]:
    out = []
    for f in sorted((ROOT / "tests").glob("test_*.py")):
        for n in ast.parse(f.read_text(encoding="utf-8")).body:
            if isinstance(n, ast.ClassDef) and any(isinstance(m, ast.FunctionDef) and m.name.startswith("test_") for m in n.body):
                name = f"tests.{f.stem}.{n.name}"
                if want in name:
                    out.append(name)
    return out


def run(name: str):
    t = time.time()
    try:
        p = subprocess.run([sys.executable, "-m", "unittest", name], cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=300, env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        return name, p.returncode, p.stderr, time.time() - t
    except subprocess.TimeoutExpired as exc:
        return name, 1, f"TIEMPO AGOTADO\n{(exc.stderr or b'').decode('utf-8', 'replace')[-1500:]}", time.time() - t


def main() -> int:
    names, total, skipped, bad = units(sys.argv[1] if len(sys.argv) > 1 else ""), 0, 0, 0
    with ThreadPoolExecutor(max(2, min(4, (os.cpu_count() or 4) // 2))) as ex:
        for name, code, err, secs in ex.map(run, names):
            n = int((re.search(r"Ran (\d+) test", err) or [0, 0])[1])
            s = int((re.search(r"skipped=(\d+)", err) or [0, 0])[1])
            total, skipped = total + n, skipped + s
            print(f"{'OK   ' if code == 0 else 'FALLO'} {name}: {n} pruebas, {s} omitidas, {secs:.0f} s", flush=True)
            if code:
                bad += 1
                print("\n".join(err.splitlines()[-60:]))
    print(f"\n{total} pruebas, {skipped} omitidas, {bad} grupos con fallos")
    return 1 if bad or not names else 0


if __name__ == "__main__":
    sys.exit(main())
