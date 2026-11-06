"""decisions_digest.py: Woden-only digest, newest first, <= 40 lines, atomic, --check. Offline."""
import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
FIX = pathlib.Path(__file__).parent / "fixtures"
if not (SCRIPTS / "decisions_digest.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("decisions_digest", SCRIPTS / "decisions_digest.py")
dd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dd)

SAMPLE = (FIX / "decisions_sample.md").read_bytes()


def body(lines):
    return [ln for ln in lines if not ln.startswith("<!--")]


def test_keeps_only_woden_lines_newest_first():
    out = dd.render(SAMPLE).splitlines()
    topics = [ln.split(" | ")[1] for ln in body(out)]
    # geass-about-woden, free-form and all-bots-about-woden stay; pb-only, geass-no-woden, not-woden go
    assert topics == ["long", "same minute b", "same minute a", "all bots woden", "free form",
                      "geass about woden", "early no time"]
    assert out[0].startswith("2026-11-02 11:00 | long |")


def test_owner_words_are_cut_to_about_80_chars():
    line = dd.render(SAMPLE).splitlines()[0]
    words = line.split(" | Owner: ")[1]
    assert len(words) <= 82 and words.endswith("…")


def test_whole_digest_is_at_most_40_lines():
    many = "\n".join(f'- 2026-11-{(i % 28) + 1:02d} {i % 24:02d}:00 CDT | t{i} | Owner: "w" | '
                     f"Meaning: m{i} | To: woden | Logged by: woden" for i in range(100))
    out = dd.render(many.encode()).splitlines()
    assert len(out) == 40 and out[-1].startswith("<!--")


def test_register_hook_is_empty_for_now():
    assert dd.active_register_lines() == []


def test_write_is_atomic_idempotent_and_check_detects_stale(tmp_path):
    src, out = tmp_path / "decisions.md", tmp_path / "digest.md"
    shutil.copy(FIX / "decisions_sample.md", src)

    def run(*a):
        return subprocess.run([sys.executable, str(SCRIPTS / "decisions_digest.py"),
                               "--src", str(src), "--out", str(out), *a],
                              capture_output=True, timeout=30)

    assert run("--check").returncode == 1  # digest missing
    assert run().returncode == 0 and out.exists()
    assert b"UNCHANGED" in run().stdout  # same source, no rewrite
    assert run("--check").returncode == 0
    assert not list(tmp_path.glob("*.tmp"))
    with open(src, "ab") as fh:  # append one line
        fh.write(b'- 2026-11-04 09:00 CDT | new | Owner: "z" | Meaning: m | To: woden | Logged by: x\n')
    assert run("--check").returncode == 1  # stale
    assert run().returncode == 0
    assert out.read_text(encoding="utf-8").splitlines()[0].startswith("2026-11-04 09:00 | new |")
    assert run("--check").returncode == 0
