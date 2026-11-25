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
import time
from pathlib import Path

from .errors import ConfigError

_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_STORE_PATH = Path(__file__).resolve().parent.parent.parent / "var" / "dpapi_fallback.bin"
STORE_PATH_ENV = "WODEN_ETRADE_DPAPI_FILE"  # path override, for tests and proofs
_REPLACE_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4)  # a reader can hold the file for a moment

_read_error: str | None = None  # why the last `get` failed; None when it could read the store


class SecretStoreError(ConfigError):
    """The encrypted store file was not written. The reason holds no value."""


def store_path() -> Path:
    return Path(os.environ.get(STORE_PATH_ENV) or _STORE_PATH)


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
    path = store_path()
    if not path.exists():
        return {}
    raw = path.read_bytes()
    if not raw:
        return {}
    return json.loads(_unprotect(raw).decode("utf-8"))


def _save(values: dict[str, str]) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    enc = _protect(json.dumps(values).encode("utf-8"))
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")  # one temp file per writer
    try:
        tmp.write_bytes(enc)
        for delay in (*_REPLACE_RETRY_DELAYS, None):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if delay is None:
                    raise
                time.sleep(delay)
    finally:
        tmp.unlink(missing_ok=True)


def get(name: str) -> str | None:
    """Return the stored value, or None. Any failure is treated as absent.

    The failure is remembered: see `read_error`.
    """
    global _read_error
    try:
        value = _load().get(name)
    except Exception as error:
        _read_error = type(error).__name__
        return None
    _read_error = None
    return value


def read_error() -> str | None:
    """The class name of the error of the last `get`, or None when that read worked."""
    return _read_error


def set_value(name: str, value: str) -> None:
    """Write one value. Raise SecretStoreError when the encrypted write does not happen."""
    step = "read"
    try:
        values = _load()
        step = "write"
        values[name] = value
        _save(values)
    except Exception as error:
        # An OSError text holds a path or a Windows error number. Other texts can hold data.
        detail = str(error) if isinstance(error, OSError) else type(error).__name__
        raise SecretStoreError(f"secret store {step} failed: {detail}") from None
