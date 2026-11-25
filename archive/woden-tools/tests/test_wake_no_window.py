"""A wake launch must open no window on the PC (winfix, 11/25)."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from woden_data import wake

windows_only = pytest.mark.skipif(os.name != "nt", reason="Win32 creation flags")

SRC = Path(__file__).resolve().parents[1] / "src"


def _fake_popen(monkeypatch, fail_first=False):
    calls = []

    def popen(command, **kwargs):
        calls.append(kwargs)
        if fail_first and len(calls) == 1:
            raise PermissionError("breakaway refused")
        return SimpleNamespace(pid=4000 + len(calls))

    monkeypatch.setattr(wake.subprocess, "Popen", popen)
    return calls


@windows_only
def test_start_gives_a_hidden_console_not_a_detached_child(monkeypatch):
    calls = _fake_popen(monkeypatch)
    assert wake.start_hermes(["hermes"]) == 4001
    flags = calls[0]["creationflags"]
    assert flags & 0x08000000  # CREATE_NO_WINDOW
    assert not flags & 0x00000008  # no console at all = a visible window per console grandchild


@windows_only
def test_refused_breakaway_retries_without_it(monkeypatch):
    calls = _fake_popen(monkeypatch, fail_first=True)
    assert wake.start_hermes(["hermes"]) == 4002
    assert calls[0]["creationflags"] & 0x01000000
    assert calls[1]["creationflags"] == calls[0]["creationflags"] & ~0x01000000


def test_no_source_file_names_the_detached_flag():
    files = [p for p in SRC.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    assert files
    assert [str(p.relative_to(SRC)) for p in files if b"DETACHED_PROCESS" in p.read_bytes()] == []
