"""
Woden v2 — Event-Triggered Sentinel

Lightweight coroutine that polls FMP quotes every 2 min during market hours.
No Claude calls — just price checks against alert thresholds.
When tripped: triggers immediate run_cycle() with bypass + dynamic prompt override.

Alert sources:
- Automatic from positions: stop/target levels from positions/*.md
- Automatic from pipeline: entry triggers from conviction_pipeline.json
- Manual from Woden: set_alert tool
- Standing: VIX thresholds (always active)
"""

import asyncio
import json
import logging
import re
import time as _time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Quote cache (Phase 3b) — shared with FMP tools
# ---------------------------------------------------------------------------

_quote_cache: dict[str, tuple[dict, float]] = {}  # ticker → (quote_dict, timestamp)


def get_cached_quote(ticker: str) -> dict | None:
    """Return cached quote if <2min old. Used by FMP execute_get_fmp_quote."""
    ticker = ticker.upper()
    if ticker in _quote_cache:
        quote, ts = _quote_cache[ticker]
        age = _time.time() - ts
        if age < 120:  # 2 minutes
            return {**quote, "data_source": "sentinel_cache", "age_seconds": round(age)}
    return None


# ---------------------------------------------------------------------------
# ATR-relative drift (Phase 3c)
# ---------------------------------------------------------------------------

_atr_cache: dict[str, tuple[float, float]] = {}  # ticker → (atr_pct, timestamp)


async def _get_atr_pct(ticker: str) -> float:
    """Get 14-day ATR as % of price. Cached 24h. Floor 0.5%, cap 5%."""
    if ticker in _atr_cache:
        atr_pct, ts = _atr_cache[ticker]
        if _time.time() - ts < 86400:
            return atr_pct

    try:
        from backend.ai.tools.fmp import _fmp_get
        data = await _fmp_get(
            "/technical-indicators/atr",
            params={"symbol": ticker, "periodLength": 14, "timeframe": "1day"},
        )
        if data and len(data) > 0:
            atr_value = data[0].get("atr", 0)
            price = data[0].get("close", 1)
            if price > 0 and atr_value > 0:
                atr_pct = atr_value / price
                atr_pct = max(0.005, min(0.05, atr_pct))
                _atr_cache[ticker] = (atr_pct, _time.time())
                return atr_pct
    except Exception:
        pass
    return 0.02  # Default 2%

ALERTS_PATH = Path(__file__).parent.parent.parent / "data" / "sentinel_alerts.json"

# Cooldown tracking: alert_key → last_triggered_at timestamp
_alert_cooldowns: dict[str, float] = {}
ALERT_COOLDOWN_SECONDS = 1800  # 30 minutes
MEMORY_DIR = Path(__file__).parent.parent.parent / "data" / "woden_memory"
PIPELINE_PATH = Path(__file__).parent.parent.parent / "data" / "conviction_pipeline.json"

# VIX standing thresholds
VIX_ELEVATED = 25.0
VIX_CRISIS = 30.0


# ---------------------------------------------------------------------------
# Alert storage
# ---------------------------------------------------------------------------

def _load_alerts() -> list[dict]:
    if not ALERTS_PATH.exists():
        return []
    try:
        return json.loads(ALERTS_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def _save_alerts(alerts: list[dict]) -> None:
    ALERTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ALERTS_PATH.write_text(json.dumps(alerts, indent=2, default=str), encoding="utf-8")


def add_alert(
    ticker: str,
    condition: str,
    threshold: float,
    reason: str = "",
    one_shot: bool = True,
    source: str = "manual",
) -> dict:
    """Add an alert to the sentinel store."""
    alerts = _load_alerts()
    alert = {
        "ticker": ticker.upper(),
        "condition": condition,  # price_above, price_below, vix_above
        "threshold": threshold,
        "reason": reason,
        "one_shot": one_shot,
        "source": source,  # manual, position, pipeline, standing
        "created_at": datetime.now(timezone.utc).isoformat(),
        "fired": False,
    }
    alerts.append(alert)
    _save_alerts(alerts)
    return alert


def remove_alerts_for_ticker(ticker: str) -> int:
    """Remove all alerts for a ticker. Returns count removed."""
    alerts = _load_alerts()
    original = len(alerts)
    alerts = [a for a in alerts if a["ticker"].upper() != ticker.upper()]
    _save_alerts(alerts)
    return original - len(alerts)


def list_alerts() -> list[dict]:
    """List all active (unfired) alerts."""
    return [a for a in _load_alerts() if not a.get("fired")]


# ---------------------------------------------------------------------------
# Auto-generate alerts from positions and pipeline
# ---------------------------------------------------------------------------

def _sync_position_alerts() -> None:
    """Parse stop/target from position cards and create alerts."""
    positions_dir = MEMORY_DIR / "positions"
    if not positions_dir.exists():
        return

    alerts = _load_alerts()
    existing_position_tickers = {
        a["ticker"] for a in alerts
        if a.get("source") == "position" and not a.get("fired")
    }

    new_alerts = []
    for card_file in positions_dir.glob("*.md"):
        ticker = card_file.stem.upper()
        if ticker in existing_position_tickers:
            continue

        try:
            content = card_file.read_text(encoding="utf-8")
            now_iso = datetime.now(timezone.utc).isoformat()

            # Parse STOP trigger
            stop_match = re.search(r'(?:STOP|stop)[:\s]+\$?(\d+(?:\.\d+)?)', content)
            if stop_match:
                new_alerts.append({
                    "ticker": ticker, "condition": "price_below",
                    "threshold": float(stop_match.group(1)),
                    "reason": "STOP from position card",
                    "one_shot": True, "source": "position",
                    "created_at": now_iso, "fired": False,
                })

            # Parse TARGET trigger
            target_match = re.search(r'(?:TARGET|target|exit)[:\s]+\$?(\d+(?:\.\d+)?)', content)
            if target_match:
                new_alerts.append({
                    "ticker": ticker, "condition": "price_above",
                    "threshold": float(target_match.group(1)),
                    "reason": "TARGET from position card",
                    "one_shot": True, "source": "position",
                    "created_at": now_iso, "fired": False,
                })

            # Parse TRAIL trigger
            trail_match = re.search(r'TRAIL[:\s]+\$?(\d+(?:\.\d+)?)', content)
            if trail_match:
                new_alerts.append({
                    "ticker": ticker, "condition": "price_below",
                    "threshold": float(trail_match.group(1)),
                    "reason": "TRAIL from position card",
                    "one_shot": True, "source": "position",
                    "created_at": now_iso, "fired": False,
                })

            # Parse KEY_LEVEL trigger (watch both directions)
            key_match = re.search(r'KEY_LEVEL[:\s]+\$?(\d+(?:\.\d+)?)', content)
            if key_match:
                level = float(key_match.group(1))
                new_alerts.append({
                    "ticker": ticker, "condition": "price_above",
                    "threshold": level,
                    "reason": "KEY_LEVEL breakout from position card",
                    "one_shot": True, "source": "position",
                    "created_at": now_iso, "fired": False,
                })
                new_alerts.append({
                    "ticker": ticker, "condition": "price_below",
                    "threshold": level,
                    "reason": "KEY_LEVEL breakdown from position card",
                    "one_shot": True, "source": "position",
                    "created_at": now_iso, "fired": False,
                })

            # Parse TIME_LIMIT trigger
            time_match = re.search(r'TIME_LIMIT[:\s]+(\d{4}-\d{2}-\d{2})', content)
            if time_match:
                new_alerts.append({
                    "ticker": ticker, "condition": "time_expired",
                    "threshold": 0,
                    "reason": f"TIME_LIMIT {time_match.group(1)} from position card",
                    "one_shot": True, "source": "position",
                    "created_at": now_iso, "fired": False,
                    "expiry_date": time_match.group(1),
                })
        except Exception:
            continue

    if new_alerts:
        alerts.extend(new_alerts)
        _save_alerts(alerts)
        logger.info(f"Sentinel: auto-generated {len(new_alerts)} position alerts")


def _sync_pipeline_alerts() -> None:
    """Parse entry triggers from conviction pipeline."""
    if not PIPELINE_PATH.exists():
        return

    try:
        pipeline = json.loads(PIPELINE_PATH.read_text(encoding="utf-8"))
        items = pipeline if isinstance(pipeline, list) else pipeline.get("items", [])
    except (json.JSONDecodeError, OSError):
        return

    alerts = _load_alerts()
    existing_pipeline_tickers = {
        a["ticker"] for a in alerts
        if a.get("source") == "pipeline" and not a.get("fired")
    }

    new_alerts = []
    for item in items:
        ticker = item.get("ticker", "").upper()
        stage = item.get("stage", "")
        entry = item.get("entry")

        if not ticker or not entry or ticker in existing_pipeline_tickers:
            continue

        # Only create alerts for THESIS_FORMED and above
        if stage in ("THESIS_FORMED", "VERIFIED", "READY_TO_TRADE"):
            new_alerts.append({
                "ticker": ticker,
                "condition": "price_below",
                "threshold": float(entry),
                "reason": f"Pipeline entry trigger ({stage})",
                "one_shot": True,
                "source": "pipeline",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "fired": False,
            })

    if new_alerts:
        alerts.extend(new_alerts)
        _save_alerts(alerts)
        logger.info(f"Sentinel: auto-generated {len(new_alerts)} pipeline alerts")


# ---------------------------------------------------------------------------
# Core sentinel check
# ---------------------------------------------------------------------------

async def run_sentinel_check() -> list[dict]:
    """
    Run one sentinel check cycle. Returns list of triggered alerts.

    Polls FMP quotes for all alert tickers + VIX.
    Does NOT call Claude — just checks thresholds and returns triggers.
    """
    # Sync auto-alerts from positions and pipeline
    _sync_position_alerts()
    _sync_pipeline_alerts()

    alerts = _load_alerts()
    active_alerts = [a for a in alerts if not a.get("fired")]

    if not active_alerts:
        return []

    # Collect unique tickers to check
    tickers_to_check = set()
    has_vix_alert = False
    for alert in active_alerts:
        if alert["condition"] == "vix_above":
            has_vix_alert = True
        else:
            tickers_to_check.add(alert["ticker"])

    # Always check VIX for standing alerts
    tickers_to_check.add("^VIX")

    # Fetch quotes from FMP
    prices = await _batch_fmp_quotes(list(tickers_to_check))

    if not prices:
        return []

    # Update quote cache (Phase 3b)
    now_ts = _time.time()
    for sym, price in prices.items():
        _quote_cache[sym] = ({"symbol": sym, "price": price}, now_ts)

    vix_price = prices.get("^VIX") or prices.get("^GSPC")  # VIX fallback

    triggered: list[dict] = []

    for alert in active_alerts:
        ticker = alert["ticker"]
        condition = alert["condition"]
        threshold = alert["threshold"]

        if condition == "vix_above":
            if vix_price is not None and vix_price >= threshold:
                alert["fired"] = True
                alert["fired_at"] = datetime.now(timezone.utc).isoformat()
                alert["fired_price"] = vix_price
                triggered.append(alert)
        elif condition == "price_below":
            price = prices.get(ticker)
            if price is not None and price <= threshold:
                alert["fired"] = True
                alert["fired_at"] = datetime.now(timezone.utc).isoformat()
                alert["fired_price"] = price
                triggered.append(alert)
        elif condition == "price_above":
            price = prices.get(ticker)
            if price is not None and price >= threshold:
                alert["fired"] = True
                alert["fired_at"] = datetime.now(timezone.utc).isoformat()
                alert["fired_price"] = price
                triggered.append(alert)
        elif condition == "time_expired":
            expiry_date = alert.get("expiry_date")
            if expiry_date:
                try:
                    exp_dt = datetime.strptime(expiry_date, "%Y-%m-%d").date()
                    if datetime.now(timezone.utc).date() >= exp_dt:
                        alert["fired"] = True
                        alert["fired_at"] = datetime.now(timezone.utc).isoformat()
                        triggered.append(alert)
                except ValueError:
                    pass

    # Clear Mimir cache for triggered tickers (Phase 1e)
    for alert in triggered:
        try:
            from backend.ai.tools.mimir import clear_mimir_cache_for_ticker
            clear_mimir_cache_for_ticker(alert.get("ticker", ""))
        except Exception:
            pass

    # Standing VIX alerts (always active, don't remove)
    if vix_price is not None:
        if vix_price >= VIX_CRISIS:
            triggered.append({
                "ticker": "VIX",
                "condition": "vix_crisis",
                "threshold": VIX_CRISIS,
                "fired_price": vix_price,
                "reason": "VIX CRISIS level",
                "source": "standing",
                "one_shot": False,
            })
        elif vix_price >= VIX_ELEVATED:
            triggered.append({
                "ticker": "VIX",
                "condition": "vix_elevated",
                "threshold": VIX_ELEVATED,
                "fired_price": vix_price,
                "reason": "VIX elevated",
                "source": "standing",
                "one_shot": False,
            })

    # Remove one-shot alerts that fired
    alerts = [a for a in alerts if not (a.get("fired") and a.get("one_shot", True))]
    # Keep fired non-one-shot alerts but reset them
    for a in alerts:
        if a.get("fired") and not a.get("one_shot", True):
            a["fired"] = False
    _save_alerts(alerts)

    return triggered


async def _batch_fmp_quotes(tickers: list[str]) -> dict[str, float]:
    """Fetch batch quotes from FMP API. Returns ticker -> price dict."""
    import os
    import httpx

    api_key = os.getenv("FMP_API_KEY", "")
    if not api_key:
        return {}

    prices: dict[str, float] = {}

    try:
        # FMP batch quote endpoint
        symbols = ",".join(tickers[:20])  # Cap at 20
        url = f"https://financialmodelingprep.com/api/v3/quote/{symbols}"

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, params={"apikey": api_key})
            if resp.status_code == 200:
                data = resp.json()
                for item in data:
                    sym = item.get("symbol", "")
                    price = item.get("price")
                    if sym and price is not None:
                        prices[sym] = float(price)
    except Exception as e:
        logger.debug(f"Sentinel FMP batch quote failed: {e}")

    return prices


# ---------------------------------------------------------------------------
# Sentinel loop (registered as APScheduler job)
# ---------------------------------------------------------------------------

async def sentinel_job() -> None:
    """
    APScheduler job: runs every 2 min during market hours.
    Checks alerts, triggers Claude cycle if anything fires.
    """
    from backend.market.calendar import get_market_calendar

    calendar = get_market_calendar()
    now = datetime.now(timezone.utc)

    # Only run during market hours
    from zoneinfo import ZoneInfo
    CT = ZoneInfo("America/Chicago")
    now_ct = datetime.now(CT)

    if not calendar.is_trading_day(now_ct.date()):
        return
    if not calendar.is_market_open(now_ct):
        return

    # Phase 6b: News-triggered dispatch (every ~20 min)
    await _check_breaking_news()

    # v2.7: Regime transition detection (~every 30 min)
    regime_alert = await _check_regime_transition()

    triggered = await run_sentinel_check()

    # Append regime transition alert if detected
    if regime_alert:
        triggered.append(regime_alert)
        # Notify via Telegram
        try:
            from backend.ai.tools.messaging import execute_send_telegram
            old = regime_alert.get("old_regime", "?")
            new = regime_alert.get("new_regime", "?")
            await execute_send_telegram({
                "message": f"🔄 Regime shift: {old} → {new}\nReview sizing and strategy alignment."
            })
        except Exception:
            pass

    if not triggered:
        return

    # Apply cooldowns: skip alerts that fired within the last 30 min
    now_ts = _time.time()
    cooled_triggered = []
    for alert in triggered:
        key = f"{alert.get('ticker', '')}:{alert.get('condition', '')}"
        last = _alert_cooldowns.get(key, 0)
        if now_ts - last >= ALERT_COOLDOWN_SECONDS:
            _alert_cooldowns[key] = now_ts
            cooled_triggered.append(alert)
        else:
            logger.debug(f"Sentinel cooldown: skipping {key} (fired {now_ts - last:.0f}s ago)")

    if not cooled_triggered:
        return

    triggered = cooled_triggered

    # Separate VIX standing alerts (Telegram only) from price alerts (full Claude cycle)
    vix_standing = [a for a in triggered if a.get("source") == "standing"]
    price_alerts = [a for a in triggered if a.get("source") != "standing"]

    # VIX standing alerts → Telegram notification only, no Claude cycle
    if vix_standing:
        try:
            from backend.ai.tools.messaging import execute_send_telegram
            for alert in vix_standing:
                vix_price = alert.get("fired_price", "?")
                condition = alert.get("condition", "?")
                emoji = "🔴" if condition == "vix_crisis" else "🟠"
                await execute_send_telegram({
                    "message": f"{emoji} VIX {condition}: {vix_price:.1f} — monitoring only"
                })
        except Exception:
            pass

    # If only VIX standing alerts fired, don't trigger a Claude cycle
    if not price_alerts:
        return

    # Use price_alerts for the Claude cycle
    triggered = price_alerts

    logger.info(f"Sentinel triggered: {len(triggered)} alert(s)")

    # Build dynamic prompt override describing what triggered
    trigger_descriptions = []
    for alert in triggered:
        ticker = alert.get("ticker", "?")
        condition = alert.get("condition", "?")
        price = alert.get("fired_price", "?")
        reason = alert.get("reason", "")
        trigger_descriptions.append(
            f"- {ticker}: {condition} at ${price} — {reason}"
        )

    prompt_override = (
        f"SENTINEL ALERT — {len(triggered)} trigger(s) fired:\n\n"
        + "\n".join(trigger_descriptions)
        + "\n\nAssess impact on your positions and pipeline immediately. "
        "End with POSITION_ACTION or ALERT for each affected position."
    )

    # Send Telegram notification
    try:
        from backend.ai.tools.messaging import execute_send_telegram
        tg_msg = f"🚨 Sentinel: {len(triggered)} alert(s)\n" + "\n".join(trigger_descriptions[:5])
        await execute_send_telegram({"message": tg_msg})
    except Exception:
        pass

    # Dispatch targeted Ravens for context before waking Woden
    raven_context = ""
    try:
        from backend.ravens.dispatcher import dispatch_targeted
        from backend.ravens.manager import load_config

        cfg = load_config()
        responders_map = cfg.get("sentinel_raven_responders", {})

        # Determine which Ravens to dispatch based on triggering tickers
        raven_names: list[str] = []
        for alert in triggered:
            ticker = alert.get("ticker", "")
            # Simple sector heuristic — in a full implementation would lookup sector
            # For now use the default responders
            sector = "default"
            sector_ravens = responders_map.get(sector, responders_map.get("default", ["geri", "heimdall"]))
            for r in sector_ravens:
                if r not in raven_names:
                    raven_names.append(r)

        if raven_names:
            tickers_str = ", ".join(set(a.get("ticker", "") for a in triggered if a.get("ticker")))
            raven_task = (
                f"URGENT: Sentinel triggered for {tickers_str}. "
                f"Assess market context, news, and technicals for these tickers immediately."
            )
            logger.info(f"Sentinel dispatching Ravens: {raven_names} for context")
            raven_reports = await dispatch_targeted(raven_names, raven_task, timeout_s=120)

            if raven_reports:
                raven_lines = []
                for report in raven_reports:
                    raven_name = report.get("raven", "?")
                    summary = report.get("summary", "")[:200]
                    flagged = [f["ticker"] for f in report.get("flagged", [])]
                    raven_lines.append(
                        f"**{raven_name}**: {summary}"
                        + (f" | Flagged: {', '.join(flagged)}" if flagged else "")
                    )
                raven_context = "\n\n## Raven Intel\n" + "\n".join(raven_lines)

    except Exception as e:
        logger.debug(f"Sentinel Raven dispatch failed (non-critical): {e}")

    # Append Raven context to prompt
    if raven_context:
        prompt_override = prompt_override + raven_context

    # Trigger Claude cycle with bypass
    try:
        from backend.heartbeat.scheduler import get_heartbeat_scheduler
        scheduler = get_heartbeat_scheduler()
        if scheduler and scheduler._runner:
            await scheduler._runner.run_cycle(
                schedule_type="position_check",
                bypass_position_guard=True,
                label="sentinel_trigger",
                custom_task=prompt_override,
            )
    except Exception as e:
        logger.error(f"Sentinel failed to trigger Claude cycle: {e}")


# ---------------------------------------------------------------------------
# Phase 6b: News-triggered dispatch
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Regime transition detection (v2.7)
# ---------------------------------------------------------------------------

_last_known_regime: str | None = None
_REGIME_CHECK_COUNTER = 0
_REGIME_CHECK_INTERVAL = 15  # Every 15 sentinel cycles (~30 min)


async def _check_regime_transition() -> dict | None:
    """Check for regime transitions. Returns alert dict if regime changed."""
    global _last_known_regime, _REGIME_CHECK_COUNTER
    _REGIME_CHECK_COUNTER += 1
    if _REGIME_CHECK_COUNTER % _REGIME_CHECK_INTERVAL != 0:
        return None

    try:
        from backend.heartbeat.contexts import get_regime_overview
        overview = await get_regime_overview(["SPY"])
        if not overview:
            return None

        scan = overview.get("scan", {})
        if not scan:
            return None

        # Use SPY regime as the market regime
        spy_result = None
        for ticker, result in scan.items():
            if ticker.upper() == "SPY":
                spy_result = result
                break
        if not spy_result:
            # Take first result
            spy_result = next(iter(scan.values()))

        current_regime = spy_result.get("regime", "unknown")

        if _last_known_regime is None:
            _last_known_regime = current_regime
            return None

        if current_regime != _last_known_regime:
            old_regime = _last_known_regime
            _last_known_regime = current_regime
            logger.info(f"Regime transition detected: {old_regime} → {current_regime}")
            return {
                "ticker": "REGIME",
                "condition": "regime_transition",
                "threshold": 0,
                "fired_price": 0,
                "reason": f"Regime shifted: {old_regime} → {current_regime}",
                "source": "regime",
                "one_shot": False,
                "old_regime": old_regime,
                "new_regime": current_regime,
            }

        _last_known_regime = current_regime
        return None

    except Exception as e:
        logger.debug(f"Regime transition check failed: {e}")
        return None


_NEWS_CHECK_COUNTER = 0
_NEWS_CHECK_INTERVAL = 10  # Every 10 sentinel cycles (~20 min)
_BREAKING_KEYWORDS = [
    "FDA", "acquisition", "merger", "bankruptcy", "SEC", "guidance",
    "earnings", "CEO", "activist", "recall", "settlement", "downgrade",
    "upgrade", "buyout", "spinoff", "layoffs",
]
_last_news_dispatches: dict[str, float] = {}  # ticker → timestamp


async def _check_breaking_news() -> None:
    """Check market news for breaking keywords and dispatch geri on match."""
    global _NEWS_CHECK_COUNTER
    _NEWS_CHECK_COUNTER += 1
    if _NEWS_CHECK_COUNTER % _NEWS_CHECK_INTERVAL != 0:
        return

    try:
        from backend.ai.tools.fmp import execute_get_market_news
        from backend.ravens.dispatcher import dispatch_raven

        result = await execute_get_market_news({"limit": 20})
        if isinstance(result, dict) and "error" in result:
            return

        items = result if isinstance(result, list) else result.get("news", [])
        now = _time.time()
        dispatched = 0

        for item in items[:20]:
            title = (item.get("title", "") + " " + item.get("text", "")).upper()
            symbol = item.get("symbol", "") or item.get("ticker", "")

            if not symbol or len(symbol) > 5 or "." in symbol:
                continue

            symbol = symbol.upper()

            # Skip if recently dispatched
            if symbol in _last_news_dispatches and (now - _last_news_dispatches[symbol]) < 3600:
                continue

            # Check for breaking keywords
            matched = [kw for kw in _BREAKING_KEYWORDS if kw.upper() in title]
            if matched and dispatched < 2:
                _last_news_dispatches[symbol] = now
                task = f"BREAKING NEWS: {item.get('title', '')[:200]}. Analyze {symbol} impact, technicals, and thesis."
                await dispatch_raven("geri", task=task, urgent=True)
                logger.info(f"Sentinel news dispatch: geri → {symbol} (keywords: {matched[:3]})")
                dispatched += 1

    except Exception as e:
        logger.debug(f"News-triggered dispatch failed: {e}")
