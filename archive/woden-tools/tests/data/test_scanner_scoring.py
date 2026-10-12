"""Score v1: the rules and the weights are pinned here. A change to a rule or a weight must fail a test."""

from woden_data import scoring


def inputs(**kw):
    base = {"breakout": None, "rsi14": None, "volumeRatio": None, "mentions": None, "mentionsBaseline": None, "news3d": None}
    return {**base, **kw}


NAMES = ("breakout", "rsi", "volume", "mentions", "news")

# label, inputs, total, maxAvailable, {component: (points, status)}
CASES = [
    (
        "everything true",
        inputs(breakout=True, rsi14=60, volumeRatio=2.0, mentions=50, mentionsBaseline=20, news3d=5),
        6, 6, {n: (2 if n == "breakout" else 1, "scored") for n in NAMES},
    ),
    (
        "everything false",
        inputs(breakout=False, rsi14=40, volumeRatio=1.0, mentions=5, mentionsBaseline=20, news3d=0),
        0, 6, {n: (0, "scored") for n in NAMES},
    ),
    ("nothing available", inputs(), 0, 0, {n: (0, "not_available") for n in NAMES}),
    (
        "rsi 55 scores (low edge); mentions missing",
        inputs(breakout=False, rsi14=55, volumeRatio=1.0, news3d=0),
        1, 5,
        {"breakout": (0, "scored"), "rsi": (1, "scored"), "volume": (0, "scored"), "mentions": (0, "not_available"), "news": (0, "scored")},
    ),
    ("rsi 75 scores (high edge)", inputs(rsi14=75), 1, 1, {"rsi": (1, "scored"), "volume": (0, "not_available")}),
    ("rsi 54.99 does not score", inputs(rsi14=54.99), 0, 1, {"rsi": (0, "scored")}),
    ("rsi 75.01 does not score", inputs(rsi14=75.01), 0, 1, {"rsi": (0, "scored")}),
    ("volume ratio 1.3 exactly does not score", inputs(volumeRatio=1.3), 0, 1, {"volume": (0, "scored")}),
    ("volume ratio 1.31 scores", inputs(volumeRatio=1.31), 1, 1, {"volume": (1, "scored")}),
    ("news 2 scores", inputs(news3d=2), 1, 1, {"news": (1, "scored")}),
    ("news 1 does not score", inputs(news3d=1), 0, 1, {"news": (0, "scored")}),
    (
        "baseline null: mentions not available, never a no",
        inputs(breakout=True, mentions=500, mentionsBaseline=None, news3d=3),
        3, 3, {"breakout": (2, "scored"), "mentions": (0, "not_available"), "news": (1, "scored")},
    ),
    (
        "mentions null (not on the list): not available",
        inputs(mentions=None, mentionsBaseline=10.0, rsi14=60),
        1, 1, {"mentions": (0, "not_available"), "rsi": (1, "scored")},
    ),
    ("mentions equal to the baseline do not score", inputs(mentions=20, mentionsBaseline=20.0), 0, 1, {"mentions": (0, "scored")}),
    ("mentions above a fractional baseline score", inputs(mentions=21, mentionsBaseline=20.5), 1, 1, {"mentions": (1, "scored")}),
    ("breakout alone", inputs(breakout=True), 2, 2, {"breakout": (2, "scored")}),
    (
        "zero is a value, not a missing input",
        inputs(rsi14=0, volumeRatio=0, news3d=0, mentions=0, mentionsBaseline=0.0),
        0, 4,
        {"rsi": (0, "scored"), "volume": (0, "scored"), "mentions": (0, "scored"), "news": (0, "scored"), "breakout": (0, "not_available")},
    ),
]


def test_score_table():
    assert len(CASES) >= 8
    for label, given, total, available, expected in CASES:
        result = scoring.score(given)
        assert result["total"] == total, label
        assert result["maxAvailable"] == available, label
        by_name = {c["name"]: c for c in result["components"]}
        assert list(by_name) == list(NAMES), label
        for name, (points, status) in expected.items():
            assert (by_name[name]["points"], by_name[name]["status"]) == (points, status), f"{label}: {name}"
        assert result["scoredComponents"] == sum(1 for c in result["components"] if c["status"] == "scored"), label


def test_weights_and_component_shape_are_pinned():
    result = scoring.score(inputs(breakout=True, rsi14=60, volumeRatio=2, mentions=2, mentionsBaseline=1, news3d=2))
    assert scoring.VERSION == "v1"
    assert [(c["name"], c["max"]) for c in result["components"]] == [
        ("breakout", 2), ("rsi", 1), ("volume", 1), ("mentions", 1), ("news", 1)]
    for c in result["components"]:
        assert set(c) == {"name", "points", "max", "value", "rule", "status"} and c["rule"]
    assert {c["name"]: c["value"] for c in result["components"]} == {
        "breakout": True, "rsi": 60, "volume": 2, "mentions": 2, "news": 2}
    assert scoring.score({})["maxAvailable"] == 0  # absent keys count as missing


def ranked_row(symbol, total, available, ratio):
    return {"symbol": symbol, "total": total, "maxAvailable": available, "volumeRatio": ratio}


def test_tie_rule_total_then_share_then_volume_then_symbol():
    rows = [
        ranked_row("ZZZ", 3, 6, 1.0),   # total 3, share 0.50
        ranked_row("AAA", 4, 6, 0.5),   # total 4: first
        ranked_row("MMM", 3, 4, 0.9),   # total 3, share 0.75: before ZZZ
        ranked_row("CCC", 3, 4, 2.0),   # same total and share as MMM, higher volume ratio: before MMM
        ranked_row("BBB", 3, 4, 2.0),   # same as CCC: symbol A to Z puts it first
        ranked_row("NNN", 3, 4, None),  # same share, no volume ratio: last of its group
        ranked_row("QQQ", 0, 0, None),  # no data at all
    ]
    assert [r["symbol"] for r in sorted(rows, key=scoring.rank_key)] == ["AAA", "BBB", "CCC", "MMM", "NNN", "ZZZ", "QQQ"]
