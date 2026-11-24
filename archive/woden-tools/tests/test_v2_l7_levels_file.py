"""v2-L7: the watch_levels.json writer follows the contract in contracts.md."""

import json

import pytest

from woden_data.chart import levels_file as lf


def _entry(**over):
    entry = {
        "support": [24.1, 23.3],
        "resistance": [26.5],
        "gaps": [{"lo": 24.0, "hi": 24.4}],
        "trend": "flat",
        "stretch": -0.4,
        "strength_rank": 12,
        "cut": None,
        "target": None,
    }
    entry.update(over)
    return entry


def test_write_is_atomic_and_follows_contract(tmp_path):
    path = tmp_path / "state" / "watch_levels.json"
    doc = lf.build("2026-11-23T16:45:00-05:00", {"GME": _entry()})
    lf.write(doc, path)
    back = json.loads(path.read_text(encoding="utf-8"))
    assert back["v"] == 1 and back["source"] == "woden-data chart"
    assert set(back["symbols"]["GME"]) >= set(lf.REQUIRED)
    assert not list(path.parent.glob("*.tmp"))


@pytest.mark.parametrize(
    "bad",
    [
        {"trend": "sideways"},
        {"strength_rank": "3"},
        {"gaps": [{"lo": 5, "hi": 4}]},
        {"cut": "24"},
        {"support": ["x"]},
    ],
)
def test_contract_violation_is_refused(tmp_path, bad):
    doc = lf.build("2026-11-23", {"GME": _entry(**bad)})
    with pytest.raises(ValueError):
        lf.write(doc, tmp_path / "x.json")
    assert not (tmp_path / "x.json").exists()


def test_rewrite_keeps_cut_and_target_of_woden(tmp_path):
    old = lf.build("d", {"GME": _entry(cut=22.5, target=31.0)})
    new = {"GME": _entry(), "XOM": _entry()}
    lf.merge_held(new, old)
    assert new["GME"]["cut"] == 22.5 and new["GME"]["target"] == 31.0
    assert new["XOM"]["cut"] is None


def test_path_override_by_env(monkeypatch, tmp_path):
    monkeypatch.setenv(lf.ENV_FILE, str(tmp_path / "a.json"))
    assert lf.levels_path() == tmp_path / "a.json"
