"""Move secrets to another machine through a local named pipe. Windows only.

On a server with nobody logged in, only a scheduled task with a stored password can use DPAPI.
An SSH session cannot, and a task has no SSH stdin. So:

    this PC            `push`  reads the values, starts ssh, writes all lines at once
    server, SSH        `relay` reads stdin to EOF, starts the task, forwards the lines to the pipe
    server, task       `serve` owns the pipe, stores each item, reads it back, answers, exits

Protocol: one JSON object per line, ASCII only.
    request   {"name": "...", "kind": "secret", "value": "...", "nonce": "<hex>"}
    last      {"done": true}
    answer    {"name": "...", "stored": true|false, "proof": "<16 hex>", "error": "..."}
    last      {"done": true}
`proof` is the first 16 hex of sha256(nonce + value read back). The nonce is new for every push.

`kind` selects a sink (`_sinks`). Kind "browser_key" is the Edge cookie key as base64 text (see
`browser_key`); its answer has two more fields, `cookies_checked` and `cookies_good`.

No value ever goes on a command line, into a message or into a log.
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import keyring

from . import browser_key, config, dpapi_store, login, secrets
from .errors import ConfigError, ETradeError, UsageError

PIPE_NAME = r"\\.\pipe\woden-etrade-secrets"
SERVE_TIMEOUT = 120.0  # seconds with no client
IO_TIMEOUT = 30.0  # one transfer on a connected pipe
RELAY_WAIT = 60.0  # seconds for the pipe to appear
PUSH_TIMEOUT = 180.0  # the whole ssh run
MAX_BYTES = 64 * 1024

EXIT_NO_PEER = 3  # serve: no client; relay: no pipe

DEFAULT_HOST = "mauricio-server"
# Full path: a bare "ssh" lets Windows take an ssh.exe from the current folder, and this process gets the secrets.
SSH = r"C:\Windows\System32\OpenSSH\ssh.exe"
DEFAULT_REMOTE_PYTHON = r"C:\Users\you\Documents\dev\code\woden-tools\.venv\Scripts\python.exe"

WEB_NAMES = (login._DPAPI_WEB_USER, login._DPAPI_WEB_PASS)
STATIC_NAMES = (config.KEY_CONSUMER_KEY, config.KEY_CONSUMER_SECRET, *WEB_NAMES)
TOKEN_NAME = config.KEY_ACCESS_TOKEN
BROWSER_KIND = "browser_key"
BROWSER_KEY_NAME = "EDGE_PROFILE_KEY"
_COUNTS = ("cookies_checked", "cookies_good")
TEST_NAME = re.compile(r"TEST_[A-Za-z0-9_]{1,60}")
_SAFE_NAME = re.compile(r"[A-Za-z0-9_]{1,80}")

# `ssh` and `schtasks`: no window and no Ctrl+C from the parent.
_HIDDEN = 0x08000200 if os.name == "nt" else 0  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP


def proof_of(nonce: str, value: str) -> str:
    return hashlib.sha256((nonce + value).encode("utf-8")).hexdigest()[:16]


def _line(obj: dict) -> bytes:
    return (json.dumps(obj, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")


def _parse(line: bytes) -> dict | None:
    try:
        obj = json.loads(line.decode("utf-8"))
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def split_lines(data: bytes) -> list[bytes] | None:
    """The lines before the {"done": true} line. None when that line did not arrive (whole)."""
    found: list[bytes] = []
    for raw in data.removeprefix(b"\xef\xbb\xbf").split(b"\n")[:-1]:  # the last part has no newline
        line = raw.strip()
        if not line:
            continue
        obj = _parse(line)
        if obj is not None and obj.get("done") is True:
            return found
        found.append(line)
    return None


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def _warn(text: str) -> None:
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


def _without(text: str, values) -> str:
    """`text` with every sent value removed."""
    for value in sorted((v for v in values if isinstance(v, str) and len(v) >= 3), key=len, reverse=True):
        text = text.replace(value, "***")
    return text


# ---- sinks: where one item goes ----------------------------------------


@dataclass(frozen=True)
class Sink:
    allowed: Callable[[str, bool], bool]  # (name, allow_token)
    store: Callable[[str, str], None]  # (name, value); raises on a failed write
    read_back: Callable[[str], str | None]  # (name) -> the stored value
    extra: Callable[[str], dict] | None = None  # (stored value) -> more answer fields, no secret


def _secret_allowed(name: str, allow_token: bool) -> bool:
    if name in STATIC_NAMES:
        return True
    if name == TOKEN_NAME:
        return allow_token
    return TEST_NAME.fullmatch(name) is not None


def _secret_store(name: str, value: str) -> None:
    # Test items and web credentials live in the encrypted file only (as `login` stores them).
    if name in WEB_NAMES or TEST_NAME.fullmatch(name):
        dpapi_store.set_value(name, value)
    else:
        secrets.set_value(name, value)


def _secret_read_back(name: str) -> str | None:
    return dpapi_store.get(name)  # the file the server task reads, never the keyring


SINKS: dict[str, Sink] = {"secret": Sink(_secret_allowed, _secret_store, _secret_read_back)}


def default_profile() -> Path:
    return config.ROOT / config.LOGIN_PROFILE_DIR


def _browser_key_of(value: str) -> bytes:
    try:
        key = base64.b64decode(value, validate=True)
    except ValueError:
        key = b""
    if len(key) != browser_key.KEY_BYTES:
        raise UsageError("the value is not base64 of 32 bytes")
    return key


def _browser_sink(profile: Path) -> Sink:
    """The cookie key goes into `Local State` of one browser profile, wrapped by this machine."""

    def store(name: str, value: str) -> None:
        key = _browser_key_of(value)
        browser_key.refuse_if_in_use(profile)  # first: a running Edge also locks the database
        browser_key.cookie_sample(profile)  # refuse v20 or no database BEFORE the write
        browser_key.write_wrapped(profile, browser_key.wrap(key))

    def read_back(name: str) -> str:
        return base64.b64encode(browser_key.unwrap(browser_key.read_wrapped(profile))).decode("ascii")

    def counts(stored: str) -> dict:
        return dict(zip(_COUNTS, browser_key.verify_cookies(profile, _browser_key_of(stored))))

    return Sink(lambda name, allow_token: name == BROWSER_KEY_NAME, store, read_back, counts)


def _sinks(browser_profile: Path | None) -> dict[str, Sink]:
    return {**SINKS, BROWSER_KIND: _browser_sink(Path(browser_profile or default_profile()))}


def handle_item(line: bytes, allow_token: bool = False, browser_profile: Path | None = None) -> dict:
    """Store one request line and read it back. Never raises; the answer holds no value."""
    request = _parse(line) or {}
    name, kind = request.get("name"), request.get("kind")
    value, nonce = request.get("value"), request.get("nonce")
    safe_name = name if isinstance(name, str) and _SAFE_NAME.fullmatch(name) else "?"
    answer = {"name": safe_name, "stored": False, "proof": "", "error": ""}
    if safe_name == "?" or not (isinstance(value, str) and value and isinstance(nonce, str) and nonce):
        answer["error"] = "bad request line"
        return answer
    sink = _sinks(browser_profile).get(kind) if isinstance(kind, str) else None
    if sink is None:
        answer["error"] = "unknown kind"
        return answer
    if not sink.allowed(safe_name, allow_token):
        answer["error"] = "name not allowed"
        return answer
    secrets.register(value)
    try:
        sink.store(safe_name, value)
        stored = sink.read_back(safe_name)
    except ETradeError as error:
        answer["error"] = _without(error.reason, [value])
        return answer
    except Exception as error:  # the message may hold the value
        answer["error"] = f"store failed: {type(error).__name__}"
        return answer
    if stored is None:
        answer["error"] = "read back failed"
        return answer
    answer["proof"] = proof_of(nonce, stored)
    answer["stored"] = stored == value
    if not answer["stored"]:
        answer["error"] = "read back differs"
        return answer
    if sink.extra:
        try:
            answer.update(sink.extra(stored))
        except ETradeError as error:
            answer["error"] = _without(error.reason, [value])
        except Exception as error:  # the message may hold the value
            answer["error"] = f"check failed: {type(error).__name__}"
    return answer


# ---- Windows named pipe (ctypes) ---------------------------------------
# No asynchronous I/O: the server polls for the client, and a reader looks before it reads.
# So every wait for the other side has a time limit.

_PIPE_ACCESS_DUPLEX = 0x00000003
_FIRST_PIPE_INSTANCE = 0x00080000
_PIPE_WAIT_BYTES = 0x00000000
_PIPE_NOWAIT = 0x00000001
_REJECT_REMOTE_CLIENTS = 0x00000008
_GENERIC_READ_WRITE = 0x80000000 | 0x40000000
_OPEN_EXISTING = 3
_SQOS_IDENTIFICATION = 0x00100000 | 0x00010000  # a server cannot act as the client
_INVALID_HANDLE = ctypes.c_void_p(-1).value
_POLL = 0.05

_ERR_FILE_NOT_FOUND = 2
_ERR_BROKEN_PIPE = 109
_ERR_PIPE_BUSY = 231
_ERR_NO_DATA = 232
_ERR_PIPE_NOT_CONNECTED = 233
_ERR_PIPE_CONNECTED = 535
_ERR_PIPE_LISTENING = 536
_PEER_GONE = (_ERR_BROKEN_PIPE, _ERR_NO_DATA, _ERR_PIPE_NOT_CONNECTED)


class PipeError(ConfigError):
    """A Windows pipe call failed."""


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


def _dlls():
    if os.name != "nt":
        raise PipeError("the secret pipe needs Windows")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    H, D, B, P = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.c_void_p
    PD, PP = ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(ctypes.c_void_p)
    signatures = (
        (k32.CreateNamedPipeW, H, [wintypes.LPCWSTR, D, D, D, D, D, D, P]),
        (k32.ConnectNamedPipe, B, [H, P]),
        (k32.SetNamedPipeHandleState, B, [H, PD, PD, PD]),
        (k32.PeekNamedPipe, B, [H, P, D, PD, PD, PD]),
        (k32.CreateFileW, H, [wintypes.LPCWSTR, D, D, P, D, D, H]),
        (k32.ReadFile, B, [H, P, D, PD, P]),
        (k32.WriteFile, B, [H, P, D, PD, P]),
        (k32.CloseHandle, B, [H]),
        (k32.GetCurrentProcess, H, []),
        (k32.LocalFree, P, [P]),
        (adv.OpenProcessToken, B, [H, D, ctypes.POINTER(H)]),
        (adv.GetTokenInformation, B, [H, ctypes.c_int, P, D, PD]),
        (adv.ConvertSidToStringSidW, B, [P, PP]),
        (adv.ConvertStringSecurityDescriptorToSecurityDescriptorW, B, [wintypes.LPCWSTR, D, PP, PD]),
        (adv.ConvertSecurityDescriptorToStringSecurityDescriptorW, B, [P, D, D, PP, PD]),
        (adv.GetSecurityInfo, D, [H, ctypes.c_int, D, PP, PP, PP, PP, PP]),
    )
    for function, result, arguments in signatures:
        function.restype = result
        function.argtypes = arguments
    return k32, adv


def _win_error(what: str, code: int | None = None) -> PipeError:
    return PipeError(f"{what} failed (Windows error {ctypes.get_last_error() if code is None else code})")


def _take_string(k32, pointer: ctypes.c_void_p) -> str:
    try:
        return ctypes.wstring_at(pointer.value)
    finally:
        k32.LocalFree(pointer)


def current_user_sid() -> str:
    k32, adv = _dlls()
    token = wintypes.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise _win_error("OpenProcessToken")
    try:
        size = wintypes.DWORD()
        adv.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # 1 = TokenUser
        buffer = ctypes.create_string_buffer(size.value)
        if not adv.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise _win_error("GetTokenInformation")
        sid = ctypes.c_void_p.from_buffer(buffer)  # TOKEN_USER starts with the SID pointer
        text = ctypes.c_void_p()
        if not adv.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise _win_error("ConvertSidToStringSid")
        return _take_string(k32, text)
    finally:
        k32.CloseHandle(token)


def pipe_security(handle: int) -> tuple[str, str]:
    """(owner SID, DACL in SDDL form) of an open pipe handle."""
    k32, adv = _dlls()
    owner, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    # 6 = SE_KERNEL_OBJECT; 1 | 4 = owner and DACL
    code = adv.GetSecurityInfo(handle, 6, 1 | 4, ctypes.byref(owner), None, None, None, ctypes.byref(descriptor))
    if code:
        raise _win_error("GetSecurityInfo", code)
    try:
        sid_text, dacl_text = ctypes.c_void_p(), ctypes.c_void_p()
        if not adv.ConvertSidToStringSidW(owner, ctypes.byref(sid_text)):
            raise _win_error("ConvertSidToStringSid")
        owner_sid = _take_string(k32, sid_text)
        if not adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor, 1, 4, ctypes.byref(dacl_text), None
        ):
            raise _win_error("ConvertSecurityDescriptorToString")
        return owner_sid, _take_string(k32, dacl_text)
    finally:
        k32.LocalFree(descriptor)


def create_server(name: str) -> int:
    """The one instance of the pipe, for the current user only. Fails if the name exists."""
    k32, adv = _dlls()
    sid = current_user_sid()
    descriptor = ctypes.c_void_p()
    # Owner = this user. Protected DACL with one entry: this user. No Everyone, no NETWORK.
    sddl = f"O:{sid}D:P(A;;GA;;;{sid})"
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None):
        raise _win_error("security descriptor")
    try:
        attributes = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), descriptor, False)
        handle = k32.CreateNamedPipeW(
            name,
            _PIPE_ACCESS_DUPLEX | _FIRST_PIPE_INSTANCE,
            _PIPE_NOWAIT | _REJECT_REMOTE_CLIENTS,  # no blocking until a client is there (wait_client)
            1,  # one instance: a second client gets "pipe busy"
            MAX_BYTES,
            MAX_BYTES,
            0,
            ctypes.byref(attributes),
        )
        if handle == _INVALID_HANDLE:
            raise _win_error("pipe create (is the name already taken?)")
        return handle
    finally:
        k32.LocalFree(descriptor)


def close_pipe(handle: int) -> None:
    _dlls()[0].CloseHandle(handle)


def wait_client(handle: int, timeout: float) -> None:
    """Server side: wait for the one client. TimeoutError after `timeout` seconds."""
    k32, _ = _dlls()
    deadline = time.monotonic() + timeout
    while not k32.ConnectNamedPipe(handle, None):
        error = ctypes.get_last_error()
        if error in (_ERR_PIPE_CONNECTED, _ERR_NO_DATA):  # a client is, or was, there
            break
        if error != _ERR_PIPE_LISTENING:
            raise _win_error("pipe connect", error)
        if time.monotonic() >= deadline:
            raise TimeoutError
        time.sleep(_POLL)
    mode = wintypes.DWORD(_PIPE_WAIT_BYTES)
    if not k32.SetNamedPipeHandleState(handle, ctypes.byref(mode), None, None):
        error = ctypes.get_last_error()
        if error not in _PEER_GONE:
            raise _win_error("pipe mode", error)


def write_pipe(handle: int, data: bytes) -> None:
    k32, _ = _dlls()
    buffer = ctypes.create_string_buffer(data, len(data))
    moved = wintypes.DWORD()
    if not k32.WriteFile(handle, buffer, len(data), ctypes.byref(moved), None) or moved.value != len(data):
        raise _win_error("pipe write")


def _read_chunk(handle: int, timeout: float) -> bytes:
    """Next bytes from the pipe; b"" when the other side closed. TimeoutError after `timeout`."""
    k32, _ = _dlls()
    deadline = time.monotonic() + timeout
    waiting, moved = wintypes.DWORD(), wintypes.DWORD()
    while True:
        if not k32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(waiting), None):
            break
        if waiting.value:
            buffer = ctypes.create_string_buffer(4096)
            if not k32.ReadFile(handle, buffer, min(4096, waiting.value), ctypes.byref(moved), None):
                break
            return buffer.raw[: moved.value]
        if time.monotonic() >= deadline:
            raise TimeoutError
        time.sleep(_POLL)
    error = ctypes.get_last_error()
    if error in _PEER_GONE:
        return b""
    raise _win_error("pipe read", error)


def read_message(handle: int, timeout: float = IO_TIMEOUT) -> list[bytes] | None:
    """Read until the done line. None if the other side stopped before it, or sent too much."""
    data = b""
    deadline = time.monotonic() + timeout
    while len(data) <= MAX_BYTES:
        try:
            chunk = _read_chunk(handle, deadline - time.monotonic())
        except TimeoutError:
            return None
        if not chunk:
            return None
        data += chunk
        lines = split_lines(data)
        if lines is not None:
            return lines
    return None


def connect(name: str, wait: float) -> int:
    """Open the pipe as a client. Retries while it does not exist or is busy, up to `wait` seconds."""
    k32, _ = _dlls()
    deadline = time.monotonic() + wait
    while True:
        handle = k32.CreateFileW(name, _GENERIC_READ_WRITE, 0, None, _OPEN_EXISTING, _SQOS_IDENTIFICATION, None)
        if handle != _INVALID_HANDLE:
            return handle
        error = ctypes.get_last_error()
        if error not in (_ERR_FILE_NOT_FOUND, _ERR_PIPE_BUSY):
            raise _win_error("pipe open", error)
        if time.monotonic() >= deadline:
            why = "busy with another client" if error == _ERR_PIPE_BUSY else "not there"
            raise TimeoutError(why)
        time.sleep(_POLL)


# ---- serve, relay, push, check -----------------------------------------


def serve(
    name: str = PIPE_NAME,
    timeout: float = SERVE_TIMEOUT,
    allow_token: bool = False,
    browser_profile: Path | None = None,
) -> int:
    """Inside the server task: take one client, store its items, answer, exit."""
    handle = create_server(name)
    try:
        try:
            wait_client(handle, timeout)
        except TimeoutError:
            _warn(f"serve: no client in {timeout:g} s")
            return EXIT_NO_PEER
        lines = read_message(handle)
        if lines is None:
            _warn("serve: incomplete request: nothing stored")
            return config.EXIT_CONFIG
        answers = [handle_item(line, allow_token, browser_profile) for line in lines]
        for answer in answers:
            _say(f"{answer['name']} stored={answer['stored']}" + (f" error={answer['error']}" if answer["error"] else ""))
        try:
            write_pipe(handle, b"".join(_line(a) for a in answers) + _line({"done": True}))
            while _read_chunk(handle, IO_TIMEOUT):  # until the client closes: it has the answers
                pass
        except TimeoutError:
            _warn("serve: the client did not take the answers")
            return config.EXIT_CONFIG
        return config.EXIT_OK if answers and all(a["stored"] for a in answers) else config.EXIT_CONFIG
    finally:
        close_pipe(handle)


def _start_task(task: str, run=subprocess.run) -> None:
    try:
        done = run(["schtasks", "/run", "/tn", task], capture_output=True, timeout=30, creationflags=_HIDDEN)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ConfigError(f"schtasks did not run: {type(error).__name__}") from None
    if done.returncode != 0:
        raise ConfigError(f"schtasks /run failed with exit {done.returncode}")


def relay(data: bytes, name: str = PIPE_NAME, start_task: str | None = None, wait: float = RELAY_WAIT) -> int:
    """Inside the SSH session: forward a complete request to the pipe and print the answers."""
    if data and not data.endswith(b"\n"):
        data += b"\n"
    items = split_lines(data)
    if not items:
        _warn("relay: no items with a done line on stdin: nothing sent")
        return config.EXIT_USAGE
    values = [(_parse(line) or {}).get("value") for line in items]
    if start_task:
        _start_task(start_task)
    try:
        handle = connect(name, wait)
    except TimeoutError as why:
        _warn(f"relay: pipe {why} after {wait:g} s: nothing sent")
        return EXIT_NO_PEER
    try:
        if pipe_security(handle)[0] != current_user_sid():
            _warn("relay: the pipe owner is not this user: nothing sent")
            return config.EXIT_CONFIG
        write_pipe(handle, b"".join(line + b"\n" for line in items) + _line({"done": True}))
        try:
            answers = read_message(handle, IO_TIMEOUT)
        except PipeError:
            answers = None
    except TimeoutError:
        answers = None
    finally:
        close_pipe(handle)
    if answers is None:
        _warn("relay: no complete answer from the server")
        return config.EXIT_CONFIG
    good = 0
    for line in answers:
        got = _parse(line) or {}
        clean = {
            "name": _without(str(got.get("name", "?")), values),
            "stored": got.get("stored") is True,
            "proof": _without(str(got.get("proof", "")), values),
            "error": _without(str(got.get("error", "")), values),
        }
        clean.update({key: got[key] for key in _COUNTS if type(got.get(key)) is int})
        good += clean["stored"]
        _say(_line(clean).decode("ascii").strip())
    return config.EXIT_OK if good == len(items) == len(answers) else config.EXIT_CONFIG


def remote_command(remote_python: str, start_task: str | None) -> str:
    """The command line that ssh runs on the server. It holds no value."""
    if not re.fullmatch(r"[A-Za-z0-9_:\\/. ()-]+", remote_python):
        raise UsageError("--remote-python holds a character that is not allowed")
    if start_task and not re.fullmatch(r"[A-Za-z0-9_.-]+", start_task):
        raise UsageError("--start-task: use letters, digits, '_', '.' and '-' only")
    program = f'"{remote_python}"' if " " in remote_python else remote_python
    command = f"{program} -I -m woden_etrade.cli secrets relay"
    return f"{command} --start-task {start_task}" if start_task else command


def _test_items(raw: list[str]) -> dict[str, str]:
    items: dict[str, str] = {}
    for text in raw:
        name, separator, value = text.partition("=")
        if not (separator and value and TEST_NAME.fullmatch(name)):
            # never echo the text: someone may have typed a real value here
            raise UsageError("--test-item takes TEST_NAME=dummy; the name must start with TEST_")
        items[name] = value
    return items


def _read_values(names: list[str]) -> dict[str, str]:
    """The real values, with the tool's own getters. Every name must be there."""
    web: dict[str, str] = {}
    if any(name in WEB_NAMES for name in names):
        web = dict(zip(WEB_NAMES, login.web_credential()))
    values = {}
    for name in names:
        if TEST_NAME.fullmatch(name):
            raise UsageError("give a TEST_ item with --test-item, not with --names")
        value = web.get(name) if name in WEB_NAMES else secrets.get_value(name)
        if not value:
            raise ConfigError(f"{name} is not in the store: nothing sent")
        values[name] = value
    return values


def _remote(host: str, remote_python: str, start_task: str | None) -> str:
    """Check the host name; return the command that ssh runs."""
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", host):
        raise UsageError("--host is not a plain host name")
    return remote_command(remote_python, start_task)


def _run_ssh(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
    """The real `run` of a push: start `SSH` in place of the name in argv[0]."""
    if not os.path.isfile(SSH):
        raise ConfigError(f"ssh not found: {SSH} (install the Windows OpenSSH client): nothing sent")
    return subprocess.run([SSH, *argv[1:]], **kwargs)


def _send(host: str, command: str, payload: bytes, values: list[str], run) -> tuple[dict[str, dict], str]:
    """Run ssh once with all of `payload` on stdin: (answers by name, problem text or "")."""
    answers: dict[str, dict] = {}
    problem = ""
    try:
        done = run(
            ["ssh", "-o", "BatchMode=yes", host, command],
            input=payload,  # written at once, then stdin is closed
            capture_output=True,
            timeout=PUSH_TIMEOUT,
            creationflags=_HIDDEN,
        )
    except subprocess.TimeoutExpired:
        problem = f"no answer in {PUSH_TIMEOUT:g} s"
    except OSError as error:
        problem = f"ssh did not start: {type(error).__name__}"
    else:
        for line in done.stdout.splitlines():
            got = _parse(line)
            if got is not None and isinstance(got.get("name"), str):
                answers[got["name"]] = got
        if done.returncode != 0:
            detail = " ".join(done.stderr.decode("utf-8", "replace").split())
            problem = f"ssh exit {done.returncode}: {_without(detail, values)[:400]}"
    return answers, problem


def push(
    host: str = DEFAULT_HOST,
    remote_python: str = DEFAULT_REMOTE_PYTHON,
    start_task: str | None = None,
    names: list[str] | None = None,
    test_items: list[str] | None = None,
    allow_token: bool = False,
    dry_run: bool = False,
    run=_run_ssh,
) -> int:
    """On this PC: send the items to the server and check each proof. Prints no value."""
    if names and test_items:
        raise UsageError("--names does not go with --test-item")
    command = _remote(host, remote_python, start_task)
    dummies = _test_items(test_items or [])
    wanted = list(dummies) if dummies else list(dict.fromkeys(names or STATIC_NAMES))
    if not all(_secret_allowed(name, allow_token) for name in wanted):
        allowed = ", ".join(STATIC_NAMES)
        raise UsageError(f"name not allowed. Allowed: {allowed}, TEST_*; {TOKEN_NAME} needs --allow-token")
    if dry_run:
        for name in wanted:
            _say(name)
        return config.EXIT_OK

    values = dummies or _read_values(wanted)  # ALL data is ready before ssh starts
    secrets.register(*values.values())
    nonces = {name: os.urandom(16).hex() for name in values}
    payload = b"".join(
        _line({"name": name, "kind": "secret", "value": value, "nonce": nonces[name]})
        for name, value in values.items()
    ) + _line({"done": True})

    answers, problem = _send(host, command, payload, list(values.values()), run)

    all_good = True
    for name, value in values.items():
        got = answers.get(name, {})
        stored = got.get("stored") is True
        proof_ok = got.get("proof") == proof_of(nonces[name], value)
        all_good = all_good and stored and proof_ok
        _say(f"{name} stored={stored} proof_ok={proof_ok}")
        if got.get("error"):
            _warn(f"{name}: {_without(str(got['error']), values.values())}")
    if problem:
        _warn(problem)
    return config.EXIT_OK if all_good and not problem else config.EXIT_CONFIG


def push_browser_key(
    profile: Path | None = None,
    host: str = DEFAULT_HOST,
    remote_python: str = DEFAULT_REMOTE_PYTHON,
    start_task: str | None = None,
    dry_run: bool = False,
    run=_run_ssh,
) -> int:
    """On this PC: send the cookie key of the profile to the server. The profile is only read.

    Exit 0 only when the key is stored, the proof is right and every checked cookie decrypts.
    """
    command = _remote(host, remote_python, start_task)
    if dry_run:
        _say(BROWSER_KEY_NAME)
        return config.EXIT_OK
    key = browser_key.unwrap(browser_key.read_wrapped(profile or default_profile()))
    value = base64.b64encode(key).decode("ascii")
    secrets.register(value)
    nonce = os.urandom(16).hex()
    item = {"name": BROWSER_KEY_NAME, "kind": BROWSER_KIND, "value": value, "nonce": nonce}
    answers, problem = _send(host, command, _line(item) + _line({"done": True}), [value], run)

    got = answers.get(BROWSER_KEY_NAME, {})
    stored = got.get("stored") is True
    proof_ok = got.get("proof") == proof_of(nonce, value)
    checked, good = (got[name] if type(got.get(name)) is int else 0 for name in _COUNTS)
    _say(f"{BROWSER_KEY_NAME} stored={stored} proof_ok={proof_ok} cookies_good={good}/{checked}")
    if got.get("error"):
        _warn(f"{BROWSER_KEY_NAME}: {_without(str(got['error']), [value])}")
    if problem:
        _warn(problem)
    all_good = stored and proof_ok and 0 < checked == good
    return config.EXIT_OK if all_good and not problem else config.EXIT_CONFIG


def check_browser_key(profile: Path | None = None) -> int:
    """Can this process unwrap the cookie key of the profile, and does the key read the cookies?"""
    profile = profile or default_profile()
    wrapped = browser_key.read_wrapped(profile)
    try:
        key = browser_key.unwrap(wrapped)
    except browser_key.BrowserKeyError as error:
        key = None
        _warn(error.reason)
    checked, good = browser_key.verify_cookies(profile, key)
    _say(f"key={'readable' if key else 'unreadable'} cookies_good={good}/{checked}")
    return config.EXIT_OK if key and 0 < checked == good else config.EXIT_CONFIG


def _keyring_has(name: str) -> bool:
    """True when the Credential Manager holds a value the tool would use for `name`."""
    if TEST_NAME.fullmatch(name):
        return False  # test items never go there
    try:
        if name in WEB_NAMES:
            credential = keyring.get_credential(config.KEYRING_WEB_SERVICE, None)
            return bool(getattr(credential, "username" if name == WEB_NAMES[0] else "password", None))
        return bool(keyring.get_password(config.KEYRING_SERVICE, name))
    except Exception:  # a broken backend must not leak its message
        return False


def check(names: list[str] | None = None) -> int:
    """Where each name is stored. Prints no value, no length, no hash.

    store=unreadable: the encrypted file is there but this process cannot open it (for example a
    server SSH session). Exit 0 only when every name is present and the file is readable.
    """
    wanted = list(dict.fromkeys(names or (*STATIC_NAMES, TOKEN_NAME)))
    if not all(_secret_allowed(name, True) for name in wanted):
        raise UsageError("name not allowed")
    all_good = True
    for name in wanted:
        in_file = bool(dpapi_store.get(name))
        unreadable = dpapi_store.read_error() is not None
        present = in_file or _keyring_has(name)
        store = "unreadable" if unreadable else "dpapi" if in_file else "keyring" if present else "none"
        all_good = all_good and present and not unreadable
        _say(f"{name} present={present} store={store}")
    return config.EXIT_OK if all_good else config.EXIT_CONFIG


# ---- command line -------------------------------------------------------


def add_parser(sub, parser_class: type[argparse.ArgumentParser]) -> None:
    """Add `secrets check|push|serve|relay` to the `woden-etrade` parser."""
    help_text = "Check the stored secrets, or move them to a server through a named pipe. Prints no value."
    parser = sub.add_parser("secrets", help=help_text, description=help_text)
    actions = parser.add_subparsers(dest="action", required=True, parser_class=parser_class)

    def add(name: str, text: str) -> argparse.ArgumentParser:
        return actions.add_parser(name, help=text, description=text)

    p = add("check", "Per name: present=True|False and store=dpapi|keyring|none|unreadable.")
    p.add_argument("--names", nargs="+", metavar="NAME")
    p = add("push", "On this PC: send the secrets to the server over ssh and check each proof.")
    p.add_argument("--host", default=DEFAULT_HOST, help="ssh host (default %(default)s)")
    p.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON, help="python.exe of the server venv (default %(default)s)")
    p.add_argument("--start-task", metavar="NAME", help="the server task that runs `secrets serve`")
    p.add_argument("--names", nargs="+", metavar="NAME", help=f"default: {' '.join(STATIC_NAMES)}")
    p.add_argument("--allow-token", action="store_true", help=f"permit {TOKEN_NAME} in --names (serve needs it too)")
    p.add_argument("--test-item", action="append", metavar="TEST_X=dummy", help="send only dummy items; read no real secret")
    p.add_argument("--dry-run", action="store_true", help="print the names only; read nothing, open no connection")
    p = add("push-browser-key", "On this PC: send the Edge cookie key of the browser profile to the server.")
    p.add_argument("--profile", type=Path, help="browser profile of this PC, only read (default <repo>/var/browser-profile)")
    p.add_argument("--host", default=DEFAULT_HOST, help="ssh host (default %(default)s)")
    p.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON, help="python.exe of the server venv (default %(default)s)")
    p.add_argument("--start-task", metavar="NAME", help="the server task that runs `secrets serve`")
    p.add_argument("--dry-run", action="store_true", help="print the name only; read nothing, open no connection")
    p = add("check-browser-key", "Print key=readable|unreadable cookies_good=N/M. Run it in a stored-password task.")
    p.add_argument("--profile", type=Path, help="browser profile folder (default <repo>/var/browser-profile)")
    p = add("serve", "In the server task: take one client on the pipe, store its items, exit.")
    p.add_argument("--timeout", type=float, default=SERVE_TIMEOUT, help="seconds to wait for the client (default %(default)g)")
    p.add_argument("--allow-token", action="store_true", help=f"accept {TOKEN_NAME}")
    p.add_argument("--browser-profile", type=Path, help="profile that gets a browser key (default <repo>/var/browser-profile)")
    p.add_argument("--pipe", default=PIPE_NAME, help="pipe name (default %(default)s)")
    p = add("relay", "In the server SSH session: forward stdin to the pipe and print the answers.")
    p.add_argument("--start-task", metavar="NAME", help="run this scheduled task first")
    p.add_argument("--wait", type=float, default=RELAY_WAIT, help="seconds to wait for the pipe (default %(default)g)")
    p.add_argument("--pipe", default=PIPE_NAME, help="pipe name (default %(default)s)")


def run_command(args) -> int:
    if args.action == "check":
        return check(args.names)
    if args.action == "serve":
        return serve(args.pipe, args.timeout, args.allow_token, args.browser_profile)
    if args.action == "check-browser-key":
        return check_browser_key(args.profile)
    if args.action == "push-browser-key":
        return push_browser_key(args.profile, args.host, args.remote_python, args.start_task, args.dry_run)
    if args.action == "relay":
        data = sys.stdin.buffer.read(MAX_BYTES + 1)  # to EOF, before anything else
        if len(data) > MAX_BYTES:
            raise UsageError("stdin is too large")
        return relay(data, args.pipe, args.start_task, args.wait)
    return push(
        args.host,
        args.remote_python,
        args.start_task,
        args.names,
        args.test_item,
        args.allow_token,
        args.dry_run,
    )
