"""Headless-safe secret fallback: DPAPI-encrypted file, current-user scope.

Why this exists: Windows Credential Manager (used by `keyring`) needs the
interactive window station. A scheduled/cron subprocess for this same user
does not always have it, and `keyring.get_password` then raises
`KeyringError("Specified credential was not found in the Windows Credential
Manager" / "... keyring not available")`. DPAPI's `CryptProtectData` /
`CryptUnprotectData` only need the user's logon secret (loaded with the
profile, not the window station), so they work from a headless subprocess.

This is a FALLBACK, not a replacement: `secrets.py` tries the Credential
Manager first and only reads/writes this file when that raises. The file
holds the same values, encrypted with the current Windows user's DPAPI key
(CRYPTPROTECT_UI_FORBIDDEN: never prompts, fails instead). Decryptable only
by that same Windows user on this machine. No plaintext ever touches disk.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import os
from pathlib import Path

_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_STORE_PATH = Path(__file__).resolve().parent.parent.parent / "var" / "dpapi_fallback.bin"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> _DATA_BLOB:
    buf = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def _protect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob = _blob(data)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), None, None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptProtectData failed: {kernel32.GetLastError()}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def _unprotect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob = _blob(data)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptUnprotectData failed: {kernel32.GetLastError()}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def _load() -> dict[str, str]:
    if not _STORE_PATH.exists():
        return {}
    raw = _STORE_PATH.read_bytes()
    if not raw:
        return {}
    return json.loads(_unprotect(raw).decode("utf-8"))


def _save(values: dict[str, str]) -> None:
    _STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    enc = _protect(json.dumps(values).encode("utf-8"))
    tmp = _STORE_PATH.with_suffix(".tmp")
    tmp.write_bytes(enc)
    os.replace(tmp, _STORE_PATH)


def get(name: str) -> str | None:
    """Return the stored value, or None. Any failure is treated as absent."""
    try:
        return _load().get(name)
    except Exception:
        return None


def set_value(name: str, value: str) -> None:
    """Best-effort mirror write. Never raises: this is a fallback, not primary."""
    try:
        values = _load()
        values[name] = value
        _save(values)
    except Exception:
        pass
