"""The SMS code file: how a human gives the 6-digit code to a login that has no window. And the
SMS send log: at most 2 SMS in 24 hours, across runs.

    python -m woden_etrade.sms_code put --file <path>     (the code comes on stdin, never in argv)

`login` uses a code file only when WODEN_ETRADE_SMS_CODE_FILE names one (see login.py). It reads
the file one time, overwrites it and deletes it. No message from this module holds the code.

Such a login also writes the time of each SMS into the send log (var/sms-sends.json) before it
clicks "Send code". The log holds times only. There is no override of the limit.
"""

import argparse
import contextlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import clock, config

CODE_FILE_ENV = "WODEN_ETRADE_SMS_CODE_FILE"
CODE_FORMAT = re.compile(r"[0-9]{6}")
BAD_CODE = "the SMS code must be exactly 6 digits"
MAX_BYTES = 64  # 6 digits and white space: a longer file is not a code
FILE_TRIES = 5  # Windows can hold a file for a moment (a reader, a virus scan)
FILE_WAIT_SECONDS = 0.2
SEND_LOG_ENV = "WODEN_ETRADE_SMS_SEND_LOG"  # path override, for tests
DEFAULT_SEND_LOG = "var/sms-sends.json"  # under the repo root; gitignored
SEND_LIMIT = 2
SEND_WINDOW = timedelta(hours=24)
MAX_LOG_BYTES = 65536  # the log holds a few times: a longer file is damaged


class SmsCodeError(Exception):
    """The text is not a code. The message never holds the text."""


def code_file_from_env() -> Path | None:
    value = os.environ.get(CODE_FILE_ENV)
    return Path(value) if value else None


def parse(text: str) -> str:
    code = text.strip()
    if len(text) > MAX_BYTES or not CODE_FORMAT.fullmatch(code):
        raise SmsCodeError(BAD_CODE)
    return code


def _retry(action) -> None:
    for left in reversed(range(FILE_TRIES)):
        try:
            return action()
        except FileNotFoundError:
            raise
        except OSError:
            if not left:
                raise
            clock.sleep(FILE_WAIT_SECONDS)


def discard(path: Path) -> None:
    """Overwrite the file, then delete it. No file is fine. OSError if the file stays."""

    def wipe() -> None:
        with open(path, "r+b") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(0)
            handle.write(b"\0" * size)
            handle.flush()
            os.fsync(handle.fileno())
        path.unlink()

    try:
        _retry(wipe)
    except FileNotFoundError:
        pass


def take(path: Path) -> str | None:
    """None while there is no file. Else the code. The file is deleted before the code is checked."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except (FileNotFoundError, PermissionError):  # PermissionError: a writer is just replacing it
        return None
    discard(path)
    return parse(data.decode("ascii", "replace"))


# ---- the send log: at most SEND_LIMIT SMS in SEND_WINDOW ------------------


class SendLogError(Exception):
    """No SMS may be sent. The message is safe for an alert: a file name and times only."""


def send_log_path() -> Path:
    """A relative override is under the repo root, so every caller reads the same file."""
    return config.ROOT / (os.environ.get(SEND_LOG_ENV) or DEFAULT_SEND_LOG)


def read_sends(path: Path) -> list[datetime]:
    """The send times, oldest first. No file: no send yet. SendLogError if it cannot be trusted."""
    data = b""

    def read() -> None:
        nonlocal data
        with open(path, "rb") as handle:
            data = handle.read(MAX_LOG_BYTES + 1)

    try:
        _retry(read)
    except FileNotFoundError:
        return []
    except OSError as error:
        raise SendLogError(f"the SMS send log {path.name} cannot be read ({type(error).__name__})") from None
    try:
        if len(data) > MAX_LOG_BYTES:
            raise ValueError
        entries = json.loads(data.decode("utf-8"))["sends"]
        if not isinstance(entries, list):
            raise ValueError
        times = [datetime.fromisoformat(entry) for entry in entries]
        # no time zone, or a year at the edge of the calendar (the date arithmetic would overflow)
        if any(moment.tzinfo is None or not 2000 <= moment.year < 9000 for moment in times):
            raise ValueError
    except (ValueError, TypeError, KeyError, RecursionError):
        raise SendLogError(f"the SMS send log {path.name} is damaged") from None
    return sorted(times)


@contextlib.contextmanager
def _locked(path: Path):
    """One process at a time. The system drops the lock when the process ends, also on a kill."""
    with open(path, "a+b") as handle:
        handle.seek(0)
        if sys.platform == "win32":
            import msvcrt

            _retry(lambda: msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1))
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            _retry(lambda: fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB))
            yield  # closing the file drops the lock


def record_send(path: Path) -> None:
    """Call BEFORE the click on "Send code": check the limit, then write the time and flush it to
    disk. SendLogError means: do not click."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _locked(path.with_name(f"{path.name}.lock")):
            now = clock.now()
            recent = [moment for moment in read_sends(path) if now - moment < SEND_WINDOW]
            if len(recent) >= SEND_LIMIT:
                free = recent[-SEND_LIMIT] + SEND_WINDOW + timedelta(seconds=59)  # round up to a minute
                local = free.astimezone().isoformat(sep=" ", timespec="minutes")
                raise SendLogError(f"SMS limit reached ({SEND_LIMIT} in 24 h); next allowed at {local}")
            entries = [moment.astimezone(timezone.utc).isoformat() for moment in [*recent, now]]
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump({"sends": entries}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            _retry(lambda: os.replace(tmp, path))
    except OSError as error:
        raise SendLogError(f"cannot write the SMS send log {path.name} ({type(error).__name__})") from None


# ---- the code file ---------------------------------------------------------


def _create_owner_only(path: Path) -> int:
    """A new file (it must not exist) that only the current user can open. Return a descriptor."""
    if sys.platform != "win32":
        return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", ctypes.c_void_p),
            ("bInheritHandle", wintypes.BOOL),
        ]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(SecurityAttributes),
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
    ]

    def check(ok) -> None:
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    token = wintypes.HANDLE()
    check(advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)))  # TOKEN_QUERY
    try:
        user = ctypes.create_string_buffer(256)  # TOKEN_USER: the SID pointer, then its bytes
        size = wintypes.DWORD()
        check(advapi.GetTokenInformation(token, 1, user, len(user), ctypes.byref(size)))
        sid_text = ctypes.c_void_p()
        sid = ctypes.cast(user, ctypes.POINTER(ctypes.c_void_p))[0]
        check(advapi.ConvertSidToStringSidW(sid, ctypes.byref(sid_text)))
        try:
            # A protected list (nothing inherited) with one entry: full access for this user.
            sddl = f"D:P(A;;FA;;;{ctypes.wstring_at(sid_text)})"
        finally:
            kernel.LocalFree(sid_text)
    finally:
        kernel.CloseHandle(token)
    descriptor = ctypes.c_void_p()
    check(advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None))
    try:
        attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        handle = kernel.CreateFileW(  # GENERIC_WRITE, no sharing, CREATE_NEW, normal file
            str(path), 0x40000000, 0, ctypes.byref(attributes), 1, 0x80, None
        )
        check(handle not in (None, wintypes.HANDLE(-1).value))
    finally:
        kernel.LocalFree(descriptor)
    return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)


def put(path: Path, text: str) -> None:
    """Check the code and write the file in one step, readable by the current user only."""
    code = parse(text)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    discard(tmp)
    try:
        with os.fdopen(_create_owner_only(tmp), "wb") as handle:
            handle.write(code.encode("ascii"))
            handle.flush()
            os.fsync(handle.fileno())
        _retry(lambda: os.replace(tmp, path))
    finally:
        discard(tmp)  # nothing to do after a good replace


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m woden_etrade.sms_code", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    put_parser = commands.add_parser("put", help="read the 6 digits from stdin and write the code file")
    put_parser.add_argument("--file", required=True, help=f"the path that {CODE_FILE_ENV} names")
    args, extra = parser.parse_known_args(argv)
    if extra:  # never echo it: it can be the code
        sys.stderr.write("error: unexpected argument (the code goes to stdin only)\n")
        return 2
    try:
        put(Path(args.file), sys.stdin.read(MAX_BYTES + 1))
    except SmsCodeError as error:
        sys.stderr.write(f"error: {error}\n")
        return 2
    except UnicodeError:
        sys.stderr.write(f"error: {BAD_CODE}\n")
        return 2
    except OSError as error:
        sys.stderr.write(f"error: cannot write the code file ({type(error).__name__})\n")
        return 1
    print("sms code stored")
    return 0


if __name__ == "__main__":
    sys.exit(main())
