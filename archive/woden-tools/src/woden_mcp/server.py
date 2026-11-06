"""MCP server over stdio: JSON-RPC 2.0, one JSON message per line. Standard library only.

Methods: initialize, notifications/* (no reply), ping, tools/list, tools/call.
stdout carries protocol messages only. Logs go to stderr. The server exits when stdin closes.
"""

from __future__ import annotations

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from . import __version__, tools

SUPPORTED = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "woden", "version": __version__}

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602

_write_lock = threading.Lock()


def log(text: str) -> None:
    sys.stderr.write(f"woden-mcp: {text}\n")
    sys.stderr.flush()


def send(message: dict) -> None:
    line = json.dumps(message, ensure_ascii=True, separators=(",", ":"))
    with _write_lock:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def _error(req_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle(message: object) -> dict | None:
    """Return the response for one message, or None for a notification."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST, "invalid request")
    if "id" not in message:  # notification: no reply
        return None
    method, req_id, params = message.get("method"), message["id"], message.get("params") or {}
    if not isinstance(method, str) or not isinstance(params, dict):
        return _error(req_id, INVALID_REQUEST, "invalid request")
    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in SUPPORTED else SUPPORTED[0]
        return {"jsonrpc": "2.0", "id": req_id, "result": {
            "protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": "Read-only Woden tools. Results keep source, asOf and stale. On an error result, use the CLI."}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": [t.listing() for t in tools.TOOLS.values()]}}
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str):
            return _error(req_id, INVALID_PARAMS, "name is required")
        text, is_error = tools.call(name, params.get("arguments"))
        return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": text}], "isError": is_error}}
    return _error(req_id, METHOD_NOT_FOUND, f"method not found: {method[:60]}")


def _serve_line(line: str) -> None:
    try:
        message = json.loads(line)
    except ValueError:
        send(_error(None, PARSE_ERROR, "parse error"))
        return
    try:
        reply = handle(message)
    except Exception as error:  # a bug must not kill the session
        log(f"internal error {type(error).__name__}")
        reply = _error(message.get("id") if isinstance(message, dict) else None, -32603, "internal error")
    if reply is not None:
        send(reply)


def main() -> int:
    for stream, kwargs in ((sys.stdin, {"encoding": "utf-8"}), (sys.stdout, {"encoding": "utf-8", "newline": "\n"}),
                           (sys.stderr, {"encoding": "utf-8", "errors": "replace"})):
        try:
            stream.reconfigure(**kwargs)
        except (AttributeError, ValueError):
            pass
    log(f"started, {len(tools.TOOLS)} read tools")
    # Calls can take many seconds, so run them on threads. A ping must not wait for a slow quote.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for line in sys.stdin:
            if line.strip():
                pool.submit(_serve_line, line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
