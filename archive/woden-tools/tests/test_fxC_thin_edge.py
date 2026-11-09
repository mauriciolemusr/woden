"""Lane fxC: thin-edge rule of the scouting pitch bar. Conviction at or under 40% (base rate 33%) needs 2+ independent sources."""
import pytest

import fxc_helpers as x
import gate_helpers as h

pytestmark = pytest.mark.skipif(not h.available(), reason="Woden gate scripts not on this machine")


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def run(gp, tmp_path, conviction, angles, direction="LONG", pitch=x.REAL_PITCH):
    root = x.scratch(tmp_path, pitch)
    facts = {"angles": angles} if angles is not None else {}
    lines, refs = gp.thin_edge_bar(x.paths_of(gp, root), {"conviction_pct": conviction, "direction": direction}, facts)
    return (lines[0] if lines else None), refs, facts


def ang(n_independent=1, n_on_side=2, row_direction=None):
    return {"merge": "merge-0012.json", "n_angles": 2, "n_on_side": n_on_side, "n_independent": n_independent, "row_direction": row_direction}


def test_thin_edge_with_one_independent_source_refuses(gp, tmp_path):
    line, refs, _ = run(gp, tmp_path, 35, ang(n_independent=1))
    assert line["check"] == "thin_edge" and line["result"] == "REFUSE"
    assert "conviction 35% <= thin_edge_max_conviction_pct 40%" in line["text"] and "independent sources 1 [n_independent] vs needed 2" in line["text"]
    assert refs and "[thin_edge]" in refs[0]


def test_thin_edge_passes_with_two_independent_sources(gp, tmp_path):
    line, refs, _ = run(gp, tmp_path, 38, ang(n_independent=2))
    assert line["result"] == "PASS" and refs == []


def test_conviction_over_the_cap_prints_no_line(gp, tmp_path):
    assert run(gp, tmp_path / "a", 41, ang(n_independent=1))[0] is None  # 41 is not thin
    assert run(gp, tmp_path / "b", 40, ang(n_independent=1))[0]["result"] == "REFUSE"  # 40 is thin (at or under)


def test_without_n_independent_it_falls_back_to_n_angles_and_says_so(gp, tmp_path):
    line, _, _ = run(gp, tmp_path, 36, ang(n_independent=None, n_on_side=2))
    assert line["result"] == "PASS" and "n_angles: n_independent absent from merge-0012.json" in line["text"]
    line, _, _ = run(gp, tmp_path / "b", 36, ang(n_independent=None, n_on_side=1))
    assert line["result"] == "REFUSE"


def test_merge_direction_against_the_verdict_counts_zero_sources(gp, tmp_path):
    line, _, _ = run(gp, tmp_path, 36, ang(n_independent=3, row_direction="SHORT"), direction="LONG")
    assert line["result"] == "REFUSE" and "merge direction SHORT != verdict direction LONG" in line["text"]


def test_no_merge_row_or_bad_conviction_fails_closed(gp, tmp_path):
    line, _, _ = run(gp, tmp_path / "a", 30, None)
    assert line["result"] == "REFUSE" and "no merge row" in line["text"]
    line, _, _ = run(gp, tmp_path / "b", "medium", ang(n_independent=5))
    assert line["result"] == "REFUSE" and "fail closed" in line["text"]


def test_thresholds_come_from_the_config(gp, tmp_path):
    pitch = dict(x.REAL_PITCH, thin_edge_max_conviction_pct=50, thin_edge_min_independent_sources=3)
    line, _, _ = run(gp, tmp_path, 48, ang(n_independent=2), pitch=pitch)
    assert line["result"] == "REFUSE" and "thin_edge_max_conviction_pct 50%" in line["text"] and "needed 3" in line["text"]
