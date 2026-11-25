"""The cookie key of an Edge profile: unwrap it here, wrap it again on another machine. Windows only.

Edge encrypts cookie values with one AES-256-GCM key. The key is in `<profile>\\Local State`
(`os_crypt.encrypted_key`: base64 of b"DPAPI" + the key wrapped by DPAPI of the Windows user).
A copy of the profile is useless on another machine until the key is wrapped again there
(`secret_pipe` moves it, kind "browser_key").

A cookie value is b"v10" + 12 byte nonce + ciphertext + 16 byte tag. From cookie database
version 24 the plaintext starts with SHA-256 of the cookie's host_key.

The key is a secret of the same class as the broker password: never printed, logged or written
unwrapped. No cookie name, host or value leaves this module.
"""

from __future__ import annotations

import base64
import contextlib
import ctypes
import hashlib
import json
import os
import sqlite3
from ctypes import wintypes
from pathlib import Path

from . import dpapi_store
from .errors import ConfigError

KEY_BYTES = 32
PREFIX = b"DPAPI"
COOKIE_DB = Path("Default", "Network", "Cookies")
LOCK_FILES = ("lockfile", "SingletonLock")  # in the profile folder while the browser runs on it
HASH_VERSION = 24  # the first cookie database version with the host hash in the plaintext
SAMPLE = 20  # cookies that `verify_cookies` decrypts at most

_NONCE = slice(3, 15)
_TAG_BYTES = 16


class BrowserKeyError(ConfigError):
    """The browser key cannot be read, written or checked. The reason holds no secret."""


# ---- Local State -------------------------------------------------------


def _local_state(profile_dir) -> Path:
    return Path(profile_dir) / "Local State"


def _load_state(profile_dir) -> dict:
    try:
        state = json.loads(_local_state(profile_dir).read_bytes().decode("utf-8-sig"))
        crypt = state["os_crypt"]
        crypt["encrypted_key"]  # must be there
    except (OSError, ValueError, KeyError, TypeError):
        raise BrowserKeyError(f"no readable Local State with a cookie key in {profile_dir}") from None
    if "app_bound_encrypted_key" in crypt:
        raise BrowserKeyError(
            "Local State holds app_bound_encrypted_key (app-bound cookie encryption): this method does not work"
        )
    return state


def read_wrapped(profile_dir) -> bytes:
    """The wrapped key of the profile, with its DPAPI prefix."""
    try:
        wrapped = base64.b64decode(_load_state(profile_dir)["os_crypt"]["encrypted_key"], validate=True)
    except (ValueError, TypeError):
        raise BrowserKeyError("the cookie key in Local State is not base64") from None
    if not wrapped.startswith(PREFIX):
        raise BrowserKeyError("the cookie key in Local State does not start with DPAPI")
    return wrapped


def unwrap(wrapped: bytes) -> bytes:
    """The 32 byte key. CryptUnprotectData, current user, no entropy."""
    if not wrapped.startswith(PREFIX):
        raise BrowserKeyError("the wrapped cookie key does not start with DPAPI")
    try:
        key = dpapi_store._unprotect(wrapped[len(PREFIX) :])
    except OSError:
        raise BrowserKeyError(
            "DPAPI cannot unwrap the cookie key here (other machine or user, or no stored-password task)"
        ) from None
    if len(key) != KEY_BYTES:
        raise BrowserKeyError("the unwrapped cookie key is not 32 bytes")
    return key


def wrap(key: bytes) -> bytes:
    """DPAPI prefix + CryptProtectData of the key, same scope as `unwrap`."""
    if len(key) != KEY_BYTES:
        raise BrowserKeyError("the cookie key is not 32 bytes")
    try:
        return PREFIX + dpapi_store._protect(key)
    except OSError as error:
        raise BrowserKeyError(f"DPAPI cannot wrap the cookie key here: {error}") from None


def _held(path: Path) -> bool:
    """True when a process has `path` open. Opening with no sharing changes nothing."""
    if not os.path.lexists(path):
        return False
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    # GENERIC_READ, share nothing, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT (a link stays a link)
    handle = k32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x00200000, None)
    if handle == wintypes.HANDLE(-1).value:
        return ctypes.get_last_error() != 2  # 2 = gone in the meantime
    k32.CloseHandle(handle)
    return False


_IN_USE = "the browser profile is in use: close Edge, then try again"


def refuse_if_in_use(profile_dir) -> None:
    """Raise while a browser holds a lock file of the profile."""
    if any(_held(Path(profile_dir) / name) for name in LOCK_FILES):
        raise BrowserKeyError(_IN_USE)


def write_wrapped(profile_dir, wrapped: bytes) -> None:
    """Replace `os_crypt.encrypted_key` in Local State. Every other value stays.

    Refuses while the browser runs on the profile.
    """
    if not wrapped.startswith(PREFIX):
        raise BrowserKeyError("the wrapped cookie key does not start with DPAPI")
    refuse_if_in_use(profile_dir)
    state = _load_state(profile_dir)
    state["os_crypt"]["encrypted_key"] = base64.b64encode(wrapped).decode("ascii")
    path = _local_state(profile_dir)
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")  # holds the WRAPPED key only
    try:
        temp.write_bytes(json.dumps(state, separators=(",", ":")).encode("ascii"))
        os.replace(temp, path)
    except PermissionError:  # a sharing violation
        raise BrowserKeyError(_IN_USE) from None
    except OSError as error:
        raise BrowserKeyError(f"Local State write failed: {type(error).__name__}") from None
    finally:
        with contextlib.suppress(OSError):
            temp.unlink(missing_ok=True)


# ---- cookies ------------------------------------------------------------


def _gcm(key: bytes, nonce: bytes, data: bytes, tag: bytes | None = None):
    """AES-256-GCM with Windows BCrypt, no extra authenticated data.

    With `tag`: decrypt; the plaintext, or None when the tag does not match.
    Without `tag`: encrypt; (ciphertext, tag). Tests and proofs use that.
    """
    bcrypt = ctypes.WinDLL("bcrypt")
    H, U, P = ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p
    PH, PU = ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)

    class ModeInfo(ctypes.Structure):  # BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO
        _fields_ = [
            ("cbSize", U), ("dwInfoVersion", U),
            ("pbNonce", P), ("cbNonce", U),
            ("pbAuthData", P), ("cbAuthData", U),
            ("pbTag", P), ("cbTag", U),
            ("pbMacContext", P), ("cbMacContext", U),
            ("cbAAD", U), ("cbData", ctypes.c_ulonglong), ("dwFlags", U),
        ]

    cipher = [H, P, U, P, P, U, P, U, PU, U]
    for function, arguments in (
        (bcrypt.BCryptOpenAlgorithmProvider, [PH, wintypes.LPCWSTR, wintypes.LPCWSTR, U]),
        (bcrypt.BCryptSetProperty, [H, wintypes.LPCWSTR, P, U, U]),
        (bcrypt.BCryptGenerateSymmetricKey, [H, PH, P, U, P, U, U]),
        (bcrypt.BCryptEncrypt, cipher),
        (bcrypt.BCryptDecrypt, cipher),
        (bcrypt.BCryptDestroyKey, [H]),
        (bcrypt.BCryptCloseAlgorithmProvider, [H, U]),
    ):
        function.argtypes = arguments
        function.restype = ctypes.c_long  # NTSTATUS

    def check(status: int, what: str) -> None:
        if status:
            raise BrowserKeyError(f"{what} failed (status 0x{status & 0xFFFFFFFF:08x})")

    algorithm, handle = ctypes.c_void_p(), ctypes.c_void_p()
    check(bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(algorithm), "AES", None, 0), "BCrypt open")
    try:
        mode = ctypes.create_unicode_buffer("ChainingModeGCM")
        check(bcrypt.BCryptSetProperty(algorithm, "ChainingMode", mode, ctypes.sizeof(mode), 0), "BCrypt mode")
        secret = ctypes.create_string_buffer(key, len(key))
        try:
            check(
                bcrypt.BCryptGenerateSymmetricKey(algorithm, ctypes.byref(handle), None, 0, secret, len(key), 0),
                "BCrypt key",
            )
        finally:
            ctypes.memset(secret, 0, len(key))
        nonce_buffer = ctypes.create_string_buffer(nonce, len(nonce))
        tag_buffer = ctypes.create_string_buffer(tag or b"", _TAG_BYTES)
        info = ModeInfo(
            cbSize=ctypes.sizeof(ModeInfo),
            dwInfoVersion=1,
            pbNonce=ctypes.addressof(nonce_buffer),
            cbNonce=len(nonce),
            pbTag=ctypes.addressof(tag_buffer),
            cbTag=_TAG_BYTES,
        )
        source = ctypes.create_string_buffer(data, len(data))
        target = ctypes.create_string_buffer(len(data) or 1)
        moved = wintypes.ULONG()
        operation = bcrypt.BCryptEncrypt if tag is None else bcrypt.BCryptDecrypt
        status = operation(
            handle, source, len(data), ctypes.byref(info), None, 0, target, len(data), ctypes.byref(moved), 0
        )
        if tag is not None and status & 0xFFFFFFFF == 0xC000A002:  # STATUS_AUTH_TAG_MISMATCH
            return None
        check(status, "BCrypt cipher")
        output = target.raw[: moved.value]
        return (output, tag_buffer.raw) if tag is None else output
    finally:
        if handle:
            bcrypt.BCryptDestroyKey(handle)
        bcrypt.BCryptCloseAlgorithmProvider(algorithm, 0)


def cookie_sample(profile_dir) -> list[tuple[str, bytes]]:
    """Up to SAMPLE (host_key, encrypted v10 value) rows. Opens the database read-only.

    Refuses a database with v20 (app-bound) values or one older than version 24.
    The rows stay in this process: callers pass them to `_good` and drop them.
    """
    path = Path(profile_dir).resolve() / COOKIE_DB
    if not path.is_file():
        raise BrowserKeyError(f"no cookie database in {profile_dir} (copy Default\\Network too)")
    try:
        with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            version = db.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()
            app_bound = db.execute(
                "SELECT COUNT(*) FROM cookies WHERE substr(encrypted_value, 1, 3) = X'763230'"
            ).fetchone()[0]
            rows = db.execute(
                "SELECT host_key, encrypted_value FROM cookies "
                "WHERE substr(encrypted_value, 1, 3) = X'763130' LIMIT ?",
                (SAMPLE,),
            ).fetchall()
        too_old = int(version[0]) < HASH_VERSION
    except (sqlite3.Error, TypeError, ValueError) as error:
        raise BrowserKeyError(f"cannot read the cookie database: {type(error).__name__}") from None
    if app_bound:
        raise BrowserKeyError("the cookie database holds v20 (app-bound) cookies: this method does not work")
    if too_old:
        raise BrowserKeyError(f"the cookie database is older than version {HASH_VERSION}: not supported")
    return rows


def _good(key: bytes, host: str, value: bytes) -> bool:
    if len(value) < _NONCE.stop + _TAG_BYTES:
        return False
    plain = _gcm(key, value[_NONCE], value[_NONCE.stop : -_TAG_BYTES], value[-_TAG_BYTES:])
    return plain is not None and plain[:32] == hashlib.sha256(host.encode("utf-8")).digest()


def verify_cookies(profile_dir, key: bytes | None) -> tuple[int, int]:
    """(checked, good): how many sampled cookies `key` decrypts. `key=None`: none are good."""
    rows = cookie_sample(profile_dir)
    good = sum(_good(key, host, value) for host, value in rows) if key else 0
    return len(rows), good
