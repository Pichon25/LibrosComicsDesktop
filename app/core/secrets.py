"""Claves de acceso cifradas con la protección de datos de Windows (DPAPI).

Sólo las puede descifrar el mismo usuario de Windows en el mismo equipo. Nunca se guardan en texto plano: si el
cifrado no está disponible, la clave se rechaza en vez de guardarse sin proteger.
"""
from __future__ import annotations

import base64
import ctypes
import sys
from ctypes import wintypes

PREFIX = "dpapi:"


class SecretError(Exception):
    pass


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _call(name: str, raw: bytes) -> bytes:
    if sys.platform != "win32":
        raise SecretError("El cifrado de claves sólo está disponible en Windows.")
    buf = ctypes.create_string_buffer(raw, len(raw))
    src, dst = _Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    fn = getattr(ctypes.windll.crypt32, name)
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):      # 1 = sin ventanas
        raise SecretError("Windows no pudo cifrar o descifrar la clave.")
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.data)


def protect(text: str) -> str:
    return PREFIX + base64.b64encode(_call("CryptProtectData", text.encode("utf-8"))).decode("ascii") if text else ""


def reveal(stored: str) -> str:
    """Clave en claro, o cadena vacía si se guardó en otro equipo o con otro usuario."""
    if not str(stored or "").startswith(PREFIX):
        return ""
    try:
        return _call("CryptUnprotectData", base64.b64decode(stored[len(PREFIX):])).decode("utf-8")
    except (SecretError, ValueError):
        return ""
