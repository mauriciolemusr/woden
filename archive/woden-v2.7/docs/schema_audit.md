# Woden Database Schema Audit

> **Date:** 2026-02-01
> **Status:** Complete

This document audits all data elements used in the frontend and backend, verifying database coverage and identifying gaps.

---

## Summary

| Category | Frontend Elements | Backend Models | DB Tables | Coverage |
|----------|------------------|----------------|-----------|----------|
| Trading | 5 | 5 | 5 | ✅ 100% |
| Orders | 2 | 2 | 2 | ✅ 100% |
| Positions | 2 | 2 | 2 | ✅ 100% |
| Market Data | 3 | 3 | 3 | ✅ 100% |
| Persona/Evolution | 3 | 3 | 3 | ✅ 100% |
| Patterns/Learning | 2 | 2 | 2 | ✅ 100% |
| Logging | 1 | 1 | 1 | ✅ 100% |
| Configuration | 5 | 1 (file) | 0 | ⚠️ Partial |
| Notifications | 3 | 0 | 0 | ❌ Missing |
| Sessions | 1 | 0 | 0 | ❌ Missing |

---

## Existing Database Tables

### Trade Lifecycle (5 tables)

| Table | Model | Purpose | Columns |
|-------|-------|---------|---------|
| `trade_proposals` | `TradeProposalModel` | Proposed trades awaiting confirmation | id, symbol, side, quantity, entry_price, stop_loss, take_profit, rationale, status, fingerprint, created_at, updated_at |
| `trade_entries` | `TradeEntryModel` | Completed trade executions | id, proposal_id, actual_entry_price, actual_quantity, filled_at |
| `orders` | `OrderModel` | Broker orders submitted | id, proposal_id, broker_order_id, order_type, status, limit_price, created_at |
| `order_fills` | `OrderFillModel` | Order fill/execution records | id, order_id, filled_qty, fill_price, commission, filled_at |

### Positions (2 tables)

| Table | Model | Purpose | Columns |
|-------|-------|---------|---------|
| `positions` | `PositionModel` | Open/closed positions | id, proposal_id, symbol, side, quantity, entry_quantity, entry_price, current_price, average_cost, unrealized_pnl, unrealized_pnl_percent, realized_pnl, status, strategy_name, opened_at, closed_at, created_at, updated_at |
| `stop_monitors` | `StopMonitorModel` | Stop loss/take profit monitors | id, position_id, stop_type, stop_price, stop_percentage, trail_amount, trailing_high, take_profit_1/2/3, take_profit_1/2/3_pct, is_active, triggered_at, trigger_reason, created_at, updated_at |

### Market Data (3 tables)

| Table | Model | Purpose | Columns |
|-------|-------|---------|---------|
| `watchlists` | `WatchlistModel` | User watchlists | id, name, is_default, created_at, updated_at |
| `watchlist_items` | `WatchlistItemModel` | Watchlist symbols | id, watchlist_id, symbol, alert_prices, created_at, updated_at |
| `quotes` | `QuoteModel` | Cached market quotes | id, symbol, last_price, bid, ask, volume, timestamp, created_at, updated_at |

### Persona & Evolution (3 tables)

| Table | Model | Purpose | Columns |
|-------|-------|---------|---------|
| `personas` | `PersonaModel` | AI trading personas | id, version, name, traits, trading_style, is_active, created_at, updated_at |
| `trading_rules` | `TradingRuleModel` | Persona trading rules | id, persona_id, rule_type, condition, action, is_enabled, created_at, updated_at |
| `evolution_events` | `EvolutionEventModel` | Persona evolution history | id, persona_id, trait_changes, trigger_reason, created_at |

### Patterns & Learning (2 tables)

| Table | Model | Purpose | Columns |
|-------|-------|---------|---------|
| `patterns` | `PatternModel` | Detected trading patterns | id, type, symbol, description, significance, confidence, detected_at, created_at, updated_at |
| `mistakes` | `MistakeModel` | Trading mistakes log | id, trade_id, category, severity, description, lesson_learned, created_at, updated_at |

### Logging (1 table)

| Table | Model | Purpose | Columns |
|-------|-------|---------|---------|
| `log_entries` | `LogEntryModel` | System logs | id, level, category, message, timestamp, metadata |

---

## Frontend Data Elements

### Trading Types (`frontend/src/types/trading.ts`)

| Type | DB Coverage | Notes |
|------|-------------|-------|
| `Position` | ✅ `positions` | All fields mapped |
| `Proposal` | ✅ `trade_proposals` | All fields mapped |
| `Trade` | ✅ `trade_entries` | All fields mapped |
| `Portfolio` | ✅ Computed | Aggregated from positions |
| `Alert` | ⚠️ Partial | type=SYSTEM uses log_entries, type=PRICE needs quotes |
| `HistoryStats` | ✅ Computed | Aggregated from trade_entries |

### Config Settings (`frontend/src/stores/configStore.ts`)

| Setting Category | DB Coverage | Notes |
|------------------|-------------|-------|
| `TradingSettings` | ⚠️ File-based | `config.json` - planned for DB in D37 |
| `ApiSettings` | ⚠️ File-based | `config.json` - planned for DB in D37 |
| `DatabaseSettings` | ⚠️ File-based | `config.json` - planned for DB in D37 |
| `MessagingSettings` | ❌ None | Needs `notification_preferences` table |
| `ServerSettings` | ⚠️ Read-only | Runtime values, not persisted |

### Messaging Settings (Missing)

Frontend defines but no DB model exists:
- `enableDiscord: boolean`
- `enableTelegram: boolean`
- `enableWhatsApp: boolean`

**Required:** `NotificationPreferences` model with:
- Channel enabled flags (whatsapp, discord, telegram)
- Quiet hours configuration
- Per-channel settings

---

## Backend Data Elements Not in DB

### Configuration (`backend/config.py`)

| Element | Current Storage | Recommendation |
|---------|-----------------|----------------|
| Trading mode | `config.json` | Move to `system_settings` (D37) |
| API keys | `.env` / `config.json` | Keep in env for security |
| Risk parameters | `config.json` | Move to `system_settings` (D37) |

### Scheduler (`backend/coordinator/scheduler.py`)

| Element | Current Storage | Recommendation |
|---------|-----------------|----------------|
| Task schedules | In-memory | Keep in-memory (runtime) |
| Task run history | In-memory | Add to `trading_sessions` |
| Session start/end | None | Add `trading_sessions` table |

---

## Missing Tables (To Be Created)

### 1. NotificationPreferences

**Purpose:** Store user notification channel preferences

```sql
CREATE TABLE notification_preferences (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    -- Channel enabled flags
    whatsapp_enabled BOOLEAN NOT NULL DEFAULT false,
    discord_enabled BOOLEAN NOT NULL DEFAULT false,
    telegram_enabled BOOLEAN NOT NULL DEFAULT false,

    -- Quiet hours (when NOT to send notifications)
    quiet_hours_enabled BOOLEAN NOT NULL DEFAULT false,
    quiet_hours_start TIME,  -- e.g., 22:00
    quiet_hours_end TIME,    -- e.g., 07:00

    -- Per-channel settings (JSONB for flexibility)
    whatsapp_settings JSONB DEFAULT '{}',
    discord_settings JSONB DEFAULT '{}',
    telegram_settings JSONB DEFAULT '{}',

    -- Notification types to send
    notify_proposals BOOLEAN NOT NULL DEFAULT true,
    notify_fills BOOLEAN NOT NULL DEFAULT true,
    notify_stop_triggers BOOLEAN NOT NULL DEFAULT true,
    notify_daily_summary BOOLEAN NOT NULL DEFAULT true,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

### 2. TradingSessions

**Purpose:** Track trading session lifecycle and statistics

```sql
CREATE TABLE trading_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    -- Session timing
    start_time TIMESTAMPTZ NOT NULL DEFAULT now(),
    end_time TIMESTAMPTZ,

    -- Trading mode during session
    mode VARCHAR(20) NOT NULL DEFAULT 'supervised',  -- supervised, paper, live

    -- Session statistics (updated during session)
    stats JSONB NOT NULL DEFAULT '{}',
    -- Expected stats structure:
    -- {
    --   "proposals_generated": 0,
    --   "proposals_confirmed": 0,
    --   "proposals_rejected": 0,
    --   "trades_executed": 0,
    --   "total_pnl": 0.0,
    --   "win_count": 0,
    --   "loss_count": 0
    -- }

    -- Scheduler task execution log
    tasks_executed JSONB NOT NULL DEFAULT '[]',
    -- Expected structure:
    -- [
    --   {"task": "market_prep", "executed_at": "...", "result": "success"},
    --   {"task": "daily_summary", "executed_at": "...", "result": "success"}
    -- ]

    -- Notes (for weekly reflection)
    notes TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_trading_sessions_start_time ON trading_sessions(start_time);
CREATE INDEX ix_trading_sessions_mode ON trading_sessions(mode);
```

---

## Enum Types Summary

| Enum | Values | Used In |
|------|--------|---------|
| `pattern_type` | technical, behavioral, seasonal, fundamental, correlation | patterns |
| `mistake_category` | entry_timing, exit_timing, position_sizing, risk_management, emotional, analysis, execution | mistakes |
| `mistake_severity` | low, medium, high, critical | mistakes |
| `log_level` | debug, info, warning, error, critical | log_entries |

No new enums needed for `notification_preferences` or `trading_sessions` - using VARCHAR and JSONB for flexibility.

---

## Migration Plan

### Migration 006: Additional Tables

Creates:
1. `notification_preferences` table
2. `trading_sessions` table

See: `backend/migrations/versions/006_additional_tables.py`

---

## Verification Checklist

After migration:

- [ ] `alembic upgrade head` succeeds
- [ ] `notification_preferences` table created with all columns
- [ ] `trading_sessions` table created with all columns
- [ ] Indexes created on appropriate columns
- [ ] Foreign keys (if any) are valid
- [ ] Default values work correctly

---

## Related Deliverables

| Deliverable | Description | Tables Affected |
|-------------|-------------|-----------------|
| D37 | Config Persistence | `system_settings` (separate) |
| D39 | WhatsApp Session Persistence | `whatsapp_sessions` (separate) |
| D40 | Woden Memory System | `trading_memory`, `daily_logs` (separate) |
| D41 | Schema Audit | `notification_preferences`, `trading_sessions` |
