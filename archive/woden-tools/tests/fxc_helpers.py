"""Shared setup for the fxC tests (liquidity gate, premium vs headroom, thin edge in gate_pitch).

Scratch --root only. No E*TRADE call: option_contract / options_headroom are replaced with fakes.
"""
import json

import gate_helpers as h

SYM = "ABC"
OPT = {"kind": "PUT", "qty": 1, "strike": 95.0, "expiry": "2026-12-18"}


def contract(oi=500, bid=4.0, ask=4.4, volume=120, quote_type="REALTIME", as_of="2026-11-09T09:00:00-06:00"):
    mid = (bid + ask) / 2.0
    return {"bid": bid, "ask": ask, "mid": mid, "oi": oi, "volume": volume, "quote_type": quote_type, "as_of": as_of}


def scratch(tmp_path, pitch=None):
    """-> (gate_pitch module paths dict builder input): a scratch root with an optional scout_config.json `pitch` block."""
    root = h.make_root(tmp_path)
    if pitch is not None:
        d = root / "workspace" / "state"
        d.mkdir(parents=True, exist_ok=True)
        (d / "scout_config.json").write_text(json.dumps({"version": 1, "pitch": pitch}), encoding="utf-8")
    return root


def paths_of(gp, root):
    return gp.g.root_paths(str(root))


REAL_PITCH = {"min_angles_agree": 2, "min_strike_oi": 100, "flag_spread_pct_mid": 20, "max_spread_pct_mid": 30,
              "max_premium_usd": "options_headroom_at_gate", "thin_edge_max_conviction_pct": 40,
              "thin_edge_min_independent_sources": 2}


def run_option_bar(gp, tmp_path, monkeypatch, c, headroom=578.42, allowed=True, vehicle=None, pitch=REAL_PITCH):
    """-> ({check: line}, refusals, facts)."""
    root = scratch(tmp_path, pitch)
    monkeypatch.setattr(gp, "option_contract", lambda *a, **k: (c, None) if c is not None else (None, "boom"))
    monkeypatch.setattr(gp, "options_headroom", lambda p: (headroom, "2026-11-09T01:43:15-05:00", allowed, None if headroom is not None else "none"))
    facts = {}
    lines, refs = gp.option_bar(paths_of(gp, root), SYM, {"vehicle": dict(vehicle or OPT)}, facts)
    return {b["check"]: b for b in lines}, refs, facts
