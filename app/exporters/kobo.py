"""Detección de un lector Kobo conectado por USB (Windows lo monta como unidad extraíble con carpeta .kobo)."""
from __future__ import annotations

import ctypes
import os
import shutil
import string
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass
class KoboDevice:
    root: Path
    label: str
    free_bytes: int
    total_bytes: int
    model: str | None = None

    def __str__(self) -> str:
        name = self.label or "KOBO"
        return f"{name} ({self.root})" + (f" · {self.model}" if self.model else "")


def _volume_label(root: str) -> str:
    if sys.platform != "win32":
        return ""
    buf = ctypes.create_unicode_buffer(261)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(root), buf, 261, None, None, None, None, 0)
    return buf.value if ok else ""


def _candidate_roots() -> list[str]:
    if sys.platform == "win32":
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        roots = []
        for i, letter in enumerate(string.ascii_uppercase):
            if mask & (1 << i):
                root = f"{letter}:\\"
                # 2 = DRIVE_REMOVABLE, 3 = DRIVE_FIXED (algunos lectores aparecen como fijos)
                if ctypes.windll.kernel32.GetDriveTypeW(root) in (2, 3) and letter not in "AB":
                    roots.append(root)
        return roots
    roots = []
    for base in ("/media", "/run/media", "/Volumes"):
        if os.path.isdir(base):
            for dirpath, dirnames, _ in os.walk(base):
                roots += [os.path.join(dirpath, d) for d in dirnames]
                break
    return roots


def _model_from_version(kobo_dir: Path) -> str | None:
    # .kobo/version: "N4181A0000000,4.1.15,4.38.23038,4.1.15,4.1.15,00000000-0000-0000-0000-000000000390"
    try:
        parts = (kobo_dir / "version").read_text(errors="ignore").strip().split(",")
        return f"ID {parts[-1][-3:]} · firmware {parts[2]}" if len(parts) >= 3 else None
    except OSError:
        return None


def detect_kobo_devices() -> list[KoboDevice]:
    found = []
    for root in _candidate_roots():
        kobo_dir = Path(root) / ".kobo"
        try:
            if not kobo_dir.is_dir():
                continue
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        found.append(KoboDevice(Path(root), _volume_label(root), usage.free, usage.total, _model_from_version(kobo_dir)))
    return found
