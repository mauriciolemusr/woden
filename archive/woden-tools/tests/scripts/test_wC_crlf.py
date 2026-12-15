"""Lane wC: CRLF files (Windows autocrlf checkout, or a file written on Windows) must pass the workflow checks.

Root cause: workflow_stamp.read_text read raw bytes, so CRLF reached the fenced-json regex in validate_report.
Fix: normalize CRLF -> LF in workflow_stamp.read_text. 3 tests."""
import importlib.util
import pathlib
import subprocess
import sys

from _woden_scripts import SCRIPTS, need

FIX = pathlib.Path(__file__).parent / "fixtures" / "wA"
IRTC_NOW = "2026-11-09T04:00:00-06:00"


def _load(name):
    spec = importlib.util.spec_from_file_location("wC_" + name[:-3], need(name))
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPTS))
    spec.loader.exec_module(mod)
    return mod


def _crlf_copy(src: pathlib.Path, dst: pathlib.Path):
    data = src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    assert b"\r\n" in data
    dst.write_bytes(data)


def test_stock_thesis_crlf_pair_passes(tmp_path):
    for n in ("IRTC.md", "IRTC-review.md"):
        _crlf_copy(FIX / n, tmp_path / n)
    t = _load("wf_check_stock_thesis.py")
    assert t.check(str(tmp_path / "IRTC.md"), now=IRTC_NOW) == []


def test_stock_thesis_cli_crlf_passes(tmp_path):
    for n in ("IRTC.md", "IRTC-review.md"):
        _crlf_copy(FIX / n, tmp_path / n)
    r = subprocess.run([sys.executable, "-I", str(need("wf_check_stock_thesis.py")), "--file", str(tmp_path / "IRTC.md"),
                        "--no-stamp", "--now", IRTC_NOW], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.startswith("PASS stock-thesis"), r.stdout


def test_read_text_normalizes_crlf_and_bom(tmp_path):
    ws = _load("workflow_stamp.py")
    p = tmp_path / "x.md"
    p.write_bytes(b"\xef\xbb\xbfa\r\nb\rc\n")
    assert ws.read_text(p) == "a\nb\nc\n"
