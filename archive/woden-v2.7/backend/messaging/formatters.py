"""
Message Formatters for Woden Trading Assistant

Formats trade proposals, execution results, alerts, and other
notifications for display across messaging platforms.
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional, Union


def format_currency(value: Union[float, Decimal, int]) -> str:
    """Format a value as currency."""
    if isinstance(value, Decimal):
        value = float(value)
    return f"${value:,.2f}"


def format_percentage(value: float) -> str:
    """Format a value as percentage."""
    return f"{value * 100:.1f}%"


def format_quantity(qty: int) -> str:
    """Format quantity with commas."""
    return f"{qty:,}"


def format_timestamp(dt: datetime) -> str:
    """Format timestamp for display."""
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def format_time_remaining(expires_at: datetime) -> str:
    """Format time remaining until expiry."""
    remaining = expires_at - datetime.now()

    if remaining.total_seconds() <= 0:
        return "EXPIRED"

    minutes = int(remaining.total_seconds() // 60)
    seconds = int(remaining.total_seconds() % 60)

    if minutes > 0:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def format_trade_proposal(
    proposal_id: str,
    symbol: str,
    side: str,
    quantity: int,
    price: Optional[float],
    confidence: float,
    reasoning: str,
    expires_at: datetime
) -> str:
    """
    Format a trade proposal for messaging.

    Returns a formatted string suitable for all platforms.
    """
    action = "BUY" if side.upper() == "BUY" else "SELL"
    price_str = format_currency(price) if price else "MARKET"
    confidence_str = format_percentage(confidence)
    time_remaining = format_time_remaining(expires_at)

    lines = [
        f"TRADE PROPOSAL [{proposal_id}]",
        "",
        f"  {action} {format_quantity(quantity)} {symbol}",
        f"  Price: {price_str}",
        f"  Confidence: {confidence_str}",
        "",
        "REASONING:",
        f"  {reasoning}",
        "",
        f"Expires in: {time_remaining}",
        "",
        "Reply YES to confirm, NO to reject"
    ]

    return "\n".join(lines)


def format_trade_proposal_short(
    proposal_id: str,
    symbol: str,
    side: str,
    quantity: int,
    price: Optional[float],
    confidence: float
) -> str:
    """Format a short version of trade proposal."""
    action = "BUY" if side.upper() == "BUY" else "SELL"
    price_str = format_currency(price) if price else "MKT"
    confidence_str = format_percentage(confidence)

    return f"{action} {quantity} {symbol} @ {price_str} (conf: {confidence_str})"


def format_execution_result(
    proposal_id: str,
    order_id: str,
    symbol: str,
    side: str,
    quantity: int,
    executed_price: float,
    executed_at: Optional[datetime] = None
) -> str:
    """Format trade execution result."""
    action = "BOUGHT" if side.upper() == "BUY" else "SOLD"
    time_str = format_timestamp(executed_at) if executed_at else format_timestamp(datetime.now())

    lines = [
        "ORDER EXECUTED",
        "",
        f"  {action} {format_quantity(quantity)} {symbol}",
        f"  Price: {format_currency(executed_price)}",
        f"  Order ID: {order_id}",
        f"  Time: {time_str}"
    ]

    return "\n".join(lines)


def format_position_alert(
    alert_type: str,
    symbol: str,
    current_price: float,
    trigger_price: float,
    position_id: Optional[str] = None,
    pnl: Optional[float] = None,
    pnl_percent: Optional[float] = None
) -> str:
    """Format position alert notification."""
    alert_titles = {
        "stop_triggered": "STOP LOSS TRIGGERED",
        "take_profit": "TAKE PROFIT HIT",
        "trailing_stop": "TRAILING STOP TRIGGERED",
        "price_alert": "PRICE ALERT"
    }

    title = alert_titles.get(alert_type, "POSITION ALERT")

    lines = [
        f"{title}",
        "",
        f"  {symbol}",
        f"  Current: {format_currency(current_price)}",
        f"  Trigger: {format_currency(trigger_price)}"
    ]

    if pnl is not None:
        pnl_sign = "+" if pnl >= 0 else ""
        lines.append(f"  P&L: {pnl_sign}{format_currency(pnl)}")

    if pnl_percent is not None:
        pnl_sign = "+" if pnl_percent >= 0 else ""
        lines.append(f"  P&L %: {pnl_sign}{pnl_percent:.2f}%")

    if position_id:
        lines.append(f"  Position: {position_id}")

    return "\n".join(lines)


def format_system_notification(
    level: str,
    title: str,
    message: str,
    source: Optional[str] = None,
    timestamp: Optional[datetime] = None
) -> str:
    """Format system notification."""
    level_icons = {
        "info": "INFO",
        "warning": "WARNING",
        "error": "ERROR",
        "critical": "CRITICAL"
    }

    level_str = level_icons.get(level.lower(), level.upper())
    time_str = format_timestamp(timestamp) if timestamp else format_timestamp(datetime.now())

    lines = [
        f"[{level_str}] {title}",
        "",
        message
    ]

    if source:
        lines.append(f"Source: {source}")

    lines.append(f"Time: {time_str}")

    return "\n".join(lines)


def format_portfolio_summary(
    total_value: float,
    day_pnl: float,
    day_pnl_percent: float,
    open_pnl: float,
    cash: float,
    positions_count: int
) -> str:
    """Format portfolio summary."""
    day_sign = "+" if day_pnl >= 0 else ""
    open_sign = "+" if open_pnl >= 0 else ""

    lines = [
        "PORTFOLIO SUMMARY",
        "",
        f"  Total Value: {format_currency(total_value)}",
        f"  Cash: {format_currency(cash)}",
        f"  Positions: {positions_count}",
        "",
        f"  Day P&L: {day_sign}{format_currency(day_pnl)} ({day_sign}{day_pnl_percent:.2f}%)",
        f"  Open P&L: {open_sign}{format_currency(open_pnl)}"
    ]

    return "\n".join(lines)


def format_position_summary(
    symbol: str,
    quantity: int,
    avg_cost: float,
    current_price: float,
    market_value: float,
    pnl: float,
    pnl_percent: float,
    stop_price: Optional[float] = None,
    target_price: Optional[float] = None
) -> str:
    """Format position summary."""
    pnl_sign = "+" if pnl >= 0 else ""

    lines = [
        f"POSITION: {symbol}",
        "",
        f"  Quantity: {format_quantity(quantity)}",
        f"  Avg Cost: {format_currency(avg_cost)}",
        f"  Current: {format_currency(current_price)}",
        f"  Value: {format_currency(market_value)}",
        f"  P&L: {pnl_sign}{format_currency(pnl)} ({pnl_sign}{pnl_percent:.2f}%)"
    ]

    if stop_price:
        lines.append(f"  Stop: {format_currency(stop_price)}")

    if target_price:
        lines.append(f"  Target: {format_currency(target_price)}")

    return "\n".join(lines)


def format_confirmation_request(
    proposal_id: str,
    action: str,
    symbol: str,
    quantity: int,
    price: Optional[float] = None,
    expires_in_seconds: int = 600
) -> str:
    """Format a confirmation request message."""
    price_str = format_currency(price) if price else "MARKET"
    minutes = expires_in_seconds // 60

    lines = [
        f"CONFIRM TRADE [{proposal_id}]",
        "",
        f"  {action.upper()} {format_quantity(quantity)} {symbol} @ {price_str}",
        "",
        f"Reply within {minutes} minutes:",
        "  YES / Y - Confirm trade",
        "  NO / N - Reject trade",
        "  YES 50 - Confirm with modified quantity"
    ]

    return "\n".join(lines)


def format_daily_summary(
    date: datetime,
    starting_value: float,
    ending_value: float,
    day_pnl: float,
    day_pnl_percent: float,
    trades_executed: int,
    wins: int,
    losses: int,
    best_trade: Optional[tuple[str, float]] = None,
    worst_trade: Optional[tuple[str, float]] = None
) -> str:
    """Format daily summary."""
    pnl_sign = "+" if day_pnl >= 0 else ""

    lines = [
        f"DAILY SUMMARY - {date.strftime('%Y-%m-%d')}",
        "",
        f"  Starting: {format_currency(starting_value)}",
        f"  Ending: {format_currency(ending_value)}",
        f"  Day P&L: {pnl_sign}{format_currency(day_pnl)} ({pnl_sign}{day_pnl_percent:.2f}%)",
        "",
        f"  Trades: {trades_executed}",
        f"  Wins: {wins} | Losses: {losses}",
    ]

    if best_trade:
        lines.append(f"  Best: {best_trade[0]} ({format_currency(best_trade[1])})")

    if worst_trade:
        lines.append(f"  Worst: {worst_trade[0]} ({format_currency(worst_trade[1])})")

    return "\n".join(lines)


def format_market_status(
    market_open: bool,
    next_open: Optional[datetime] = None,
    next_close: Optional[datetime] = None,
    is_holiday: bool = False,
    holiday_name: Optional[str] = None
) -> str:
    """Format market status."""
    if is_holiday and holiday_name:
        return f"MARKET CLOSED - {holiday_name}"

    status = "OPEN" if market_open else "CLOSED"

    lines = [f"MARKET STATUS: {status}"]

    if market_open and next_close:
        lines.append(f"  Closes at: {next_close.strftime('%H:%M %Z')}")
    elif not market_open and next_open:
        lines.append(f"  Opens at: {next_open.strftime('%Y-%m-%d %H:%M %Z')}")

    return "\n".join(lines)


def format_error_message(
    error_type: str,
    message: str,
    action_required: Optional[str] = None
) -> str:
    """Format error message for user."""
    lines = [
        f"ERROR: {error_type}",
        "",
        message
    ]

    if action_required:
        lines.extend(["", f"Action required: {action_required}"])

    return "\n".join(lines)


# Platform-specific formatters

def format_for_discord(content: str) -> str:
    """Format content for Discord (code block)."""
    return f"```\n{content}\n```"


def format_for_telegram(content: str) -> str:
    """Format content for Telegram (monospace)."""
    # Telegram supports markdown with backticks for code
    return f"```\n{content}\n```"


def format_stop_loss_alert(
    symbol: str,
    current_price: float,
    stop_price: float,
    quantity: int,
    pnl: float | None = None,
) -> str:
    """Format a stop loss triggered alert for Telegram."""
    lines = [
        "STOP LOSS TRIGGERED",
        "",
        f"  {symbol}",
        f"  Current: {format_currency(current_price)}",
        f"  Stop: {format_currency(stop_price)}",
        f"  Qty: {format_quantity(quantity)}",
    ]
    if pnl is not None:
        sign = "+" if pnl >= 0 else ""
        lines.append(f"  P&L: {sign}{format_currency(pnl)}")
    return "\n".join(lines)


def format_target_hit_alert(
    symbol: str,
    current_price: float,
    target_price: float,
    quantity: int,
    pnl: float | None = None,
) -> str:
    """Format a take-profit target hit alert for Telegram."""
    lines = [
        "TARGET HIT",
        "",
        f"  {symbol}",
        f"  Current: {format_currency(current_price)}",
        f"  Target: {format_currency(target_price)}",
        f"  Qty: {format_quantity(quantity)}",
    ]
    if pnl is not None:
        sign = "+" if pnl >= 0 else ""
        lines.append(f"  P&L: {sign}{format_currency(pnl)}")
    return "\n".join(lines)


def format_position_move_alert(
    symbol: str,
    current_price: float,
    entry_price: float,
    move_pct: float,
    quantity: int,
) -> str:
    """Format a significant position move alert (e.g., 5%+) for Telegram."""
    direction = "UP" if move_pct > 0 else "DOWN"
    sign = "+" if move_pct > 0 else ""
    pnl = (current_price - entry_price) * quantity
    pnl_sign = "+" if pnl >= 0 else ""
    lines = [
        f"POSITION MOVE {direction} {sign}{move_pct:.1f}%",
        "",
        f"  {symbol}",
        f"  Entry: {format_currency(entry_price)}",
        f"  Current: {format_currency(current_price)}",
        f"  P&L: {pnl_sign}{format_currency(pnl)}",
    ]
    return "\n".join(lines)


def format_daily_suggestion_reminder() -> str:
    """Format a reminder that today's daily suggestion hasn't been viewed."""
    return (
        "DAILY SUGGESTION UNSEEN\n"
        "\n"
        "Woden posted a trade suggestion today\n"
        "that hasn't been reviewed yet.\n"
        "Open the dashboard to review."
    )


def format_broker_disconnected_alert(
    reason: str = "Token expired",
    authorize_url: str | None = None,
) -> str:
    """Format a broker disconnected alert for Telegram."""
    now = datetime.now()
    lines = [
        "BROKER DISCONNECTED",
        "",
        f"  Reason: {reason}",
        f"  Time: {format_timestamp(now)}",
        "",
    ]
    if authorize_url:
        lines.extend([
            "Tap to re-authorize:",
            authorize_url,
            "",
            "After logging in, send me the",
            "verification code shown on screen.",
        ])
    else:
        lines.extend([
            "Reply 'reauth' to get a fresh",
            "authorization link.",
        ])
    return "\n".join(lines)


def format_heartbeat_summary(schedule_type: str, content: str) -> str:
    """Format a heartbeat result summary for Telegram."""
    headers = {
        "morning_scan": "MORNING SCAN",
        "eod_review": "EOD REVIEW",
        "weekend_research": "WEEKEND RESEARCH",
    }
    header = headers.get(schedule_type, schedule_type.upper())
    summary = content[:4000]
    if len(content) > 4000:
        summary += "\n..."
    return f"{header}\n\n{summary}"


def format_schedule_proposal(
    job_id: str,
    schedule_type: str,
    trigger: str,
    run_at: str | None,
    interval_minutes: int | None,
    max_runs: int | None,
    reason: str,
    label: str,
) -> str:
    """Format a custom schedule proposal for Telegram."""
    label_line = (
        f"\U0001f4cb *{label}* \u2192 `{schedule_type}`"
        if label else
        f"\U0001f4cb `{schedule_type}`"
    )

    if trigger == "once":
        time_line = f"\U0001f550 Once at *{run_at} ET*"
    else:
        runs_note = f" (up to {max_runs} runs)" if max_runs else ""
        time_line = f"\U0001f504 Every {interval_minutes}min{runs_note}"

    reason_line = f"\U0001f4dd \"{reason}\""
    job_short = job_id[:8]

    return (
        f"\u23f0 *Woden wants to schedule:*\n"
        f"{label_line}\n"
        f"{time_line}\n"
        f"{reason_line}\n\n"
        f"Reply *yes* to approve or *no* to reject.\n"
        f"`job:{job_short}`"
    )


def format_for_platform(content: str, platform: str) -> str:
    """Format content for a specific platform."""
    formatters = {
        "discord": format_for_discord,
        "telegram": format_for_telegram,
        "web": lambda c: c
    }

    formatter = formatters.get(platform.lower(), lambda c: c)
    return formatter(content)
