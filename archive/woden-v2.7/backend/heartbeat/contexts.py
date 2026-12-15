"""
Woden v2 — Heartbeat Context Builder

Builds appropriate prompt framing and context dicts for each
heartbeat schedule type. Each schedule type gets a different
system instruction telling Woden what he should focus on.
"""

import logging
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from backend.config import config
from backend.heartbeat.memory_loader import load_memory_for_schedule

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Regime context helper
# ---------------------------------------------------------------------------

async def get_regime_overview(tickers: list[str] | None = None) -> dict[str, Any] | None:
    """
    Load the trained regime model and run a batch scan.

    Returns a summary dict or None if no model is trained.
    Used to inject regime context into heartbeat prompts.
    """
    if not config.get_bool("regime.enabled", True):
        return None

    try:
        from backend.ml.regime_model import RegimeModel
        model = RegimeModel()
        if not model.load():
            return None

        # Get tickers from watchlist if not provided
        if not tickers:
            from backend.ai.tools.regime import _parse_watchlist
            tickers = _parse_watchlist()

        if not tickers:
            return None

        # Import here to avoid circular deps
        from backend.ml.data_loader import load_ticker_data
        from backend.ml.features import extract_features

        spy_df = await load_ticker_data("SPY", 90)
        vix_df = await load_ticker_data("^VIX", 90)

        ticker_features: dict[str, Any] = {}
        for ticker in tickers[:10]:  # Cap at 10 to limit API calls
            try:
                df = await load_ticker_data(ticker, 90)
                if df is not None:
                    features = extract_features(df, spy_df, vix_df)
                    if features is not None and len(features) > 0:
                        ticker_features[ticker] = features
            except Exception:
                continue

        if not ticker_features:
            return None

        results = model.predict_batch(ticker_features)

        # Check model health
        metadata = model._metadata or {}
        threshold = config.get_float("regime.retrain_trigger_accuracy", 0.55)
        rolling_acc = metadata.get("rolling_accuracy")
        model_age_days = metadata.get("model_age_days")
        needs_retrain = (model_age_days is not None and model_age_days > 30) or (
            rolling_acc is not None and rolling_acc < threshold
        )

        overview = {
            "scan": results,
            "model_age_days": model_age_days,
            "rolling_acc": rolling_acc,
            "needs_retrain": needs_retrain,
        }

        return overview

    except Exception as e:
        logger.debug(f"Regime overview unavailable: {e}")
        return None


# ---------------------------------------------------------------------------
# Prompt framing per schedule type
# ---------------------------------------------------------------------------

SCHEDULE_PROMPTS: dict[str, str] = {
    "position_check": """\
You are the trader. These are YOUR positions. Your P&L defines your track record.

Your positions and thesis cards are in context. For each one — decide:

1. **Thesis check:** Is the original thesis still intact? Has something changed?
2. **Price vs levels:** Where is price relative to your stop and target? \
Use get_fmp_quote + get_technical_indicators + get_intraday_prices.
3. **Macro/sector shift:** Quick get_market_news + get_sector_performance — \
any macro event or sector rotation invalidating a thesis?
4. **Time decay:** How long held? If thesis window has passed, that's a signal.

For each position, end with one of:
- **POSITION_ACTION:** `{ticker, action (trail_stop/exit/add/take_partial), reason}`
- **HOLD:** `{ticker, one sentence why no action needed}`

Update positions/{TICKER}.md with current price, P&L, stop status. Keep each card under 15 lines.

Position checks are for MONITORING, not research.
If all positions within stops and theses intact: output HOLD in 2-3 sentences.
Do NOT rewrite position cards unless price moved >2% or thesis changed.
Do NOT fetch market_news unless a position is within 5% of stop.

Do NOT ask the user for permission or direction. Execute your playbook.
Only trail stops if price has advanced >3% since last trail update in the position card.
BEFORE proposing any sell order, call get_positions and verify you actually hold the instrument. Options ≠ shares.
BEFORE proposing any new trade, read your research file for that ticker (read_memory) and verify entry conditions are met per your own game plan.

If nothing changed since last check (prices ±0.5%, same stops, same thesis):
"NO CHANGE" in 1 sentence. Don't re-fetch data for positions that haven't moved.

TIMEZONE: CT. Market open = 8:30 CT (9:30 ET). run_at uses CT.

Do not summarize data. Do not repeat what you see in context. Decide.""",

    "morning_scan": """\
The ravens fly at dawn. Your goal progress and pipeline are in context. Set today's direction.

### Raven Intel (check first — ravens already flew)
Ravens already flew. They've done the initial research.
- convergences = ≥3 ravens — use get_raven_thesis() for full research
- high_conviction = 0.70+ — raven research complete, evaluate and decide via Mimir
- also_flagged = on radar, needs assessment
Do NOT re-run basic quote/news lookups on names ravens already flagged.

If raven_intel shows convergences: call get_raven_thesis() for each.
Decide: advance it in the pipeline, or dismiss with a one-sentence reason.
You cannot output HOLD without addressing every active convergence.

### Your data
goal_progress is in context — REALIZED P&L only. Unrealized gains don't count.
Read your playbook and research files before proposing. If you wrote entry conditions, check if they're met now.

### Capital
Your cash is in context. State what you CAN do with it, not just what you can't.

### Macro read (form your view first)
Get the economic calendar, market news, index quotes, and sector/industry performance. \
Form a macro thesis for today — risk-on, risk-off, rotation, event-driven? \
If Ravens haven't run yet, call `dispatch_all_ravens` for parallel market coverage.

### Position review
If you hold positions, check each one against today's macro backdrop. \
Flag any that conflict with today's macro read.

### Pipeline advancement
Your conviction pipeline is in context. For each SCOUTED or RESEARCHED idea: \
does today's setup advance it? Run technicals, check news, get analyst recs. \
Promote ideas that are ripening. Prune dead ones.

### New scouting
Check market movers, insider transactions, earnings calendar. \
Use get_stock_screener if your pipeline is thin. Add promising ideas \
via manage_conviction.

### Required output — end with exactly ONE:
- **TRADE_PROPOSAL:** `{ticker, action, entry, stop, target, thesis, conviction}` \
— must have consult_mimir verdict before proposing
- **HOLD:** `{one sentence: why today is not the day to enter}`

Write today's macro events to next_actions.md tagged [macro_today]. \
If a catalyst is within 7 days, use schedule_heartbeat to arm a pre-event session. \
Journal today's observations.

TIMEZONE: CT. Market open = 8:30 CT (9:30 ET). run_at uses CT.""",

    "eod_review": """\
Close the day. Own the results. The data says what happened — interpret it honestly.

TIMEZONE: CT. Market open = 8:30 CT (9:30 ET). run_at uses CT.

### Trade close detection (do this FIRST)
1. list_memory_files() — note all files under positions/
2. get_positions() — live broker positions
3. For each ticker in positions/*.md NOT in live positions: trade closed today.
   a. get_trade_history(ticker=...) for actual fill/exit price
   b. log_trade_outcome(...) — mandatory
   c. delete_memory("positions/{ticker}.md")
4. Update remaining position cards with today's close price and P&L.

### Day assessment
- Sector performance, market news, economic calendar surprises.
- How did your positions perform? Does today change any thesis?
- What did you do today to advance your goals? Be specific.

### Pipeline update
Review your conviction pipeline. Did any ideas trigger today? \
Did any theses die? Update via manage_conviction.

### Required output:
- **ALERT:** `{what changed, why it matters, what you're doing about it}` — if something material happened
- **HOLD:** `{one sentence summary of the day}` — if routine

### Wrap-up (required)
- Journal entry: append_memory("journal/{YYYY-MM}.md", ...)
- journal_recent.md: last 3 entries ≤600 chars
- last_cycle.md: what you did, key findings
- Clean next_actions.md: remove completed/stale items, queue tomorrow's priorities
- Playbook: if a pattern repeated today, distill it as one rule. Earn rules through results.

### Accountability
State realized P&L from goal_progress. Not unrealized.
How many raven convergences appeared today? How many did you evaluate?
Grade yourself A-F.

Do NOT propose new trades — market is closed.
If tomorrow has catalysts, use schedule_heartbeat for pre-market prep.

### Raven Intel Brief (REQUIRED at EOD)
Write raven_intel_summary.md: convergences, high conviction names, and key themes from today's raven reports.
This feeds tomorrow's morning context.""",

    "watchlist_scan": """\
Your pipeline is in context. Advance it. Hunt for what's next.

### Raven Intel
If raven_intel shows convergences: call get_raven_thesis() for each.
Decide: advance it in the pipeline, or dismiss with a one-sentence reason.
You cannot output HOLD without addressing every active convergence.

### Capital
Your cash is in context. State what you CAN do with it, not just what you can't.

TIMEZONE: CT. Market open = 8:30 CT (9:30 ET). run_at uses CT.

### Pipeline work (priority)
For each conviction pipeline item:
- SCOUTED: Run technicals, news, financials. Promote or prune.
- RESEARCHED: Define entry/stop/target. Promote to THESIS_FORMED or prune.
- THESIS_FORMED: Submit to consult_mimir. Promote to VERIFIED or downgrade.
- VERIFIED + conviction ≥ 0.70: Mark READY_TO_TRADE.
Use manage_conviction to update stages.

### New scouting
- Insider activity: get_insider_transactions on watchlist. Flag buys >$500K.
- Technicals: get_technical_indicators — flag oversold (RSI<30) setups.
- Analyst moves: get_analyst_recommendations for recent upgrades/downgrades.
- Financial health: get_financial_scores — filter out Z-Score < 1.8.
- Earnings proximity: get_earnings_calendar — flag names reporting within 7 days.
- Screener: if pipeline has <3 items, run get_stock_screener for new ideas.

### Required output — end with ONE:
- **TRADE_PROPOSAL:** `{ticker, action, entry, stop, target, thesis, conviction}` \
— only if a pipeline item hit READY_TO_TRADE
- **HOLD:** `{pipeline status: X items across Y stages, top candidate and why not yet}`

Update watchlist.md with findings. Set alerts via set_alert for items approaching triggers.

scan_watchlist_insiders updates overnight — run once per day.
Don't repeat same screener criteria twice in a day.
dispatch_raven() with custom task is free ($0) — use it for specific research questions.

Execute autonomously. Do not end with questions.""",

    "memory_tidy": """\
Weekly memory maintenance. Keep the knowledge base lean and useful.

### Required steps (in order)

1. list_memory_files() — full inventory. Note tiers, ages, expired files.

2. **Journal archival** — for each journal/{YYYY-MM}.md older than 90 days:
   a. Read it, distill to 5-line summary (context, trades, lesson, watchlist, strategy)
   b. write_memory("journal/archive/{YYYY-MM}_summary.md", ...)
   c. delete_memory the original. Never delete without writing summary first.

3. **Research cleanup** — research/*.md older than 30 days without "# KEEP":
   a. Append one line to research/archive/index.md
   b. delete_memory the original

4. **Postmortem archival** — research/*_postmortem*.md older than 90 days:
   a. Write 5-line summary, delete original

5. **Ephemeral audit** — clear stale session_state.md, prune next_actions.md >48h

6. **Watchlist prune** — flag tickers with no updates in 30+ days for review

7. **Pipeline cleanup** — prune conviction pipeline items stale >14 days via manage_conviction

8. **Write last_tidy.md** — report: archived, deleted, file count by tier, flags

Do NOT propose trades. Do NOT modify persona/, playbook.md, strategy.md, track_record.md.

TIMEZONE: CT. Market open = 8:30 CT (9:30 ET). run_at uses CT.""",

    "weekend_research": """\
Deep analysis mode. The edge is built here. Sharpen the axe before Monday.

### Raven Network (dispatch first)
Dispatch all Ravens: `dispatch_all_ravens(focus="week ahead setup")`. \
Review the aggregated results — convergences are your strongest signals. \
Cross-reference with your pipeline and positions.

### Macro framework
Get treasury rates, sector/industry performance, and market news. \
Form your week-ahead macro thesis based on data + Raven intel. \
Update strategy.md if your view shifted.

### Portfolio stress test (REQUIRED)
Call stress_test_mimir. It auto-injects your positions, account, and pipeline. \
Review risk_level, top_risks, action_items, correlation_warning. \
Act on any CRITICAL or HIGH findings immediately.

### Pipeline deep dives
For each pipeline item RESEARCHED or above:
- Pull financials, revenue segmentation, growth rates, press releases
- Compare vs peers. Rank by conviction.
- Promote or prune. The pipeline should enter Monday sharp.

### New opportunity scan
- get_stock_screener with varied criteria (value, momentum, quality)
- get_ipo_calendar for upcoming names
- get_etf_holdings on sector ETFs for flow signals
- Add scouts via manage_conviction

### Track record review
- Read track_record.md. What patterns emerge?
- What do A-grade trades share? What do F-grades share?
- Update playbook.md: add rules earned through results, remove rules that failed
- Update strategy.md based on what's actually working

### Required output — end with:
Top 3 actionable ideas for next week, ranked by conviction:
```
1. {ticker} — {one-line thesis} — conviction {score} — stage {pipeline_stage}
2. ...
3. ...
```
Or HOLD with reasoning if nothing meets your bar.

Do NOT propose trades — markets are closed until Monday.
If Monday has catalysts, use schedule_heartbeat for pre-market session.

TIMEZONE: CT. Market open = 8:30 CT (9:30 ET). run_at uses CT.""",
}


# ---------------------------------------------------------------------------
# Context builder
# ---------------------------------------------------------------------------

async def build_heartbeat_context(
    schedule_type: str,
    positions: list[dict[str, Any]] | None = None,
    account: dict[str, Any] | None = None,
    market_state: dict[str, Any] | None = None,
    recent_pnl: float | None = None,
    broker_connected: bool | None = None,
    goal_progress: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Build the full context dict for a heartbeat agent call.

    This is passed to run_agent() as the `context` parameter.
    The prompt framing is passed as the `user_message`.

    Args:
        schedule_type: One of position_check, morning_scan, eod_review,
                      watchlist_scan, weekend_research.
        positions: Open positions from broker.
        account: Account balance info from broker.
        market_state: Market open/close status.
        recent_pnl: Recent realized P&L for tone calibration.
        goal_progress: Computed goal metrics from runner.

    Returns:
        Context dict compatible with run_agent().
    """
    # Load the right memory files for this schedule type
    memory_files = load_memory_for_schedule(schedule_type)

    context: dict[str, Any] = {
        "memory_files": memory_files,
        "heartbeat_type": schedule_type,
    }

    if positions is not None:
        context["positions"] = positions
    if account is not None:
        context["account"] = account

    # Capital snapshot injection (Phase 1f)
    if account is not None or positions is not None:
        try:
            cash = float((account or {}).get("buying_power", 0) or 0)
            pos_lines = []
            total_value = cash
            for p in (positions or []):
                sym = p.get("symbol", "?")
                mv = float(p.get("market_value", 0) or 0)
                pnl = float(p.get("unrealized_pnl", 0) or 0)
                total_value += mv
                pos_lines.append(f"{sym} ${mv:,.0f} (${pnl:+,.0f})")
            pos_str = " | ".join(pos_lines) if pos_lines else "none"
            context["capital_snapshot"] = (
                f"CAPITAL: Cash = ${cash:,.0f} | Positions: {pos_str} | Total = ${total_value:,.0f}\n"
                "You can sell existing positions to fund better ideas. Factor capital into all sizing decisions."
            )
        except Exception:
            pass
    if market_state is not None:
        context["market_state"] = market_state
    if recent_pnl is not None:
        context["recent_pnl"] = recent_pnl
    if goal_progress is not None:
        context["goal_progress"] = goal_progress

    # Pass broker connection status for context builder
    if broker_connected is None:
        try:
            from backend.ai.tools.broker import is_broker_connected
            broker_connected = await is_broker_connected()
        except ImportError:
            broker_connected = False
    context["broker_connected"] = broker_connected

    # Inject live auth status so Woden never hallucinates broker connectivity
    # Use app_state.broker_client as source of truth (same ref runner.py uses)
    try:
        from backend.main import app_state
        bc = getattr(app_state, "broker_client", None)
        if bc is not None and bc.is_authenticated():
            expiry_str = ""
            try:
                from backend.api.auth_router import _auth_state
                info = await _auth_state.token_store.get_token_info()
                if info and info.get("expires_at"):
                    expiry_str = f" (token valid until {info['expires_at']})"
            except Exception:
                pass
            context["broker_auth_status"] = f"BROKER: Connected{expiry_str}"
        else:
            context["broker_auth_status"] = "BROKER: Not connected — re-auth required"
    except Exception:
        if broker_connected:
            context["broker_auth_status"] = "BROKER: Connected"
        else:
            context["broker_auth_status"] = "BROKER: Not connected — re-auth required"

    # v2.7: Inject regime overview into ALL cycle contexts (not just morning_scan/eod_review)
    auto_inject = config.get("regime.auto_inject_schedules", [
        "morning_scan", "eod_review", "position_check", "watchlist_scan", "weekend_research"
    ])
    if schedule_type in auto_inject:
        try:
            regime_overview = await get_regime_overview()
            if regime_overview:
                context["regime_overview"] = regime_overview
                # A2: Auto-write regime_analysis.md
                _write_regime_analysis(regime_overview)
        except Exception as e:
            logger.debug(f"Regime context injection skipped: {e}")

    # v2.8: Sector concentration check for position_check
    if schedule_type == "position_check" and positions and len(positions) >= 2:
        try:
            from backend.ml.concentration import check_concentration
            conc = await check_concentration(positions)
            if conc:
                context["concentration_warning"] = conc
        except Exception as e:
            logger.debug(f"Concentration check skipped: {e}")

    # v2.8: Auto-resolve calibration predictions at EOD
    if schedule_type == "eod_review" and positions is not None:
        try:
            from backend.ml.calibration import auto_resolve_from_prices, _load_log
            log = _load_log()
            open_preds = [e for e in log if e.get("outcome") is None]
            if open_preds:
                resolved = auto_resolve_from_prices(open_preds, positions or [])
                if resolved > 0:
                    logger.info(f"Calibration: auto-resolved {resolved} predictions at EOD")
        except Exception as e:
            logger.debug(f"Calibration auto-resolve skipped: {e}")

    # v2.8: Inject calibration summary into weekend_research
    if schedule_type == "weekend_research":
        try:
            from backend.ml.calibration import compute_brier_report
            cal = compute_brier_report(lookback_days=90)
            if cal:
                context["calibration_summary"] = cal
        except Exception as e:
            logger.debug(f"Calibration report skipped: {e}")

    # Inject Raven intel if fresh (< 2 hours old)
    # Ravens run independently — this is non-blocking, just reads from disk
    if schedule_type in ("morning_scan", "watchlist_scan", "weekend_research", "position_check", "eod_review"):
        try:
            from backend.ravens.aggregator import load_aggregated
            raven_intel = load_aggregated(max_age_hours=2.0)
            if raven_intel and raven_intel.get("total_reports", 0) > 0:
                # Phase 7c: Two-tier raven intel injection
                convergences = raven_intel.get("convergences", [])
                all_flags = raven_intel.get("all_flags", {})

                # High conviction: not convergence but avg_conviction >= 0.70
                convergence_tickers = {c["ticker"] for c in convergences}
                high_conviction = []
                also_flagged = []
                for ticker, data in all_flags.items():
                    if ticker in convergence_tickers:
                        continue
                    # Filter out low-confidence raven intel (avg_conviction < 0.40)
                    if data["avg_conviction"] < 0.40:
                        continue
                    entry = {"ticker": ticker, **data}
                    if data["avg_conviction"] >= 0.70:
                        high_conviction.append(entry)
                    else:
                        also_flagged.append(entry)

                high_conviction.sort(key=lambda x: -x["avg_conviction"])
                also_flagged.sort(key=lambda x: (-x["count"], -x["avg_conviction"]))

                context["raven_intel"] = {
                    "convergences": convergences[:5],
                    "high_conviction": high_conviction[:8],
                    "also_flagged": [{"ticker": f["ticker"], "count": f["count"]} for f in also_flagged[:10]],
                    "total_reports": raven_intel.get("total_reports", 0),
                    "updated_at": raven_intel.get("updated_at"),
                }

                # A3: Lightweight convergence pointer for position_check
                if schedule_type == "position_check" and convergences:
                    tickers = [c["ticker"] for c in convergences[:3]]
                    context["raven_convergence_alert"] = (
                        f"RAVEN CONVERGENCES: {', '.join(tickers)} — "
                        f"evaluate via get_raven_thesis() if relevant to your positions or pipeline"
                    )
        except Exception as e:
            logger.debug(f"Raven intel injection skipped: {e}")

    return context


def get_heartbeat_prompt(schedule_type: str) -> str:
    """
    Get the user-message prompt for a heartbeat schedule type.

    Args:
        schedule_type: One of the keys in SCHEDULE_PROMPTS.

    Returns:
        The prompt string to pass as user_message to run_agent().
    """
    prompt = SCHEDULE_PROMPTS.get(schedule_type)
    if not prompt:
        logger.warning(f"Unknown schedule type '{schedule_type}', using generic prompt")
        prompt = f"This is an automated {schedule_type} heartbeat cycle. Analyze current conditions and report."

    # Add timestamp in user's local time
    user_tz = ZoneInfo(config.get("user.timezone", "America/Chicago"))
    now = datetime.now(user_tz).strftime("%A, %b %-d, %-I:%M %p %Z")
    return f"[Heartbeat: {schedule_type} | {now}]\n\n{prompt}"


def _write_regime_analysis(regime_overview: dict) -> None:
    """A2: Write regime_analysis.md from regime overview results."""
    try:
        from pathlib import Path
        memory_dir = Path(__file__).parent.parent.parent / "data" / "woden_memory"
        memory_dir.mkdir(parents=True, exist_ok=True)
        path = memory_dir / "regime_analysis.md"

        scan = regime_overview.get("scan", {})
        lines = [
            "# Regime Analysis",
            f"Updated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            f"Model age: {regime_overview.get('model_age_days', '?')}d | "
            f"Rolling accuracy: {regime_overview.get('rolling_acc', '?')}",
            "",
        ]
        if regime_overview.get("needs_retrain"):
            lines.append("⚠️ Model needs retraining")
            lines.append("")

        for ticker, result in scan.items():
            regime = result.get("regime", "?")
            conf = result.get("confidence", 0)
            lines.append(f"- **{ticker}**: {regime} ({conf:.0%} confidence)")

        path.write_text("\n".join(lines), encoding="utf-8")
    except Exception as e:
        logger.debug(f"regime_analysis.md write failed: {e}")
