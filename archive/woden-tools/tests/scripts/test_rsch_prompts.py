"""The Woden prompt files that are still live name only scripts that exist. Offline; reads the profile (not in git).
The v1 prompt tests (research, critic, overview, bottom-watch, weekly) went with those files on 2026-11-25
(profiles/woden/scripts/_retired-20261125/)."""
import re

import pytest

from _woden_scripts import SCRIPTS

PROMPTS = SCRIPTS / "prompts"


def test_every_script_named_in_the_prompts_exists():
    files = [SCRIPTS / "position_manager_prompt.md"] + sorted(PROMPTS.glob("*.md"))
    if not PROMPTS.exists():
        pytest.skip("prompts folder missing")
    names = set()
    for f in files:
        names |= set(re.findall(r"scripts/([A-Za-z0-9_]+\.py)", f.read_text(encoding="utf-8")))
    assert names, "no scripts named"
    missing = sorted(n for n in names if not (SCRIPTS / n).exists())
    assert not missing, missing
