# Architecture

This page holds only what is decided. Open questions are not listed here.

## Shape

- **One core service** runs on your server and owns:
  - the data and all numbers
  - the records
  - the scheduler and the agent queue
  - the order path
- **Everything else is a client** of the core's local API:
  - the Telegram bot (Hermes)
  - the agents, through the `woden` CLI
  - the web app
- **Plug-ins sit at the edges:** brokers, data sources, model providers, notifiers.

## The core's parts

| Part | Job |
|---|---|
| API | The only way in. Every client has its own key |
| Broker | Session, accounts, positions, orders. E*TRADE first |
| Data | Pulls market data, filings and news through adapters. Stores each value with its source and time |
| Compute | Every number: P&L, returns, indicators, levels, comparison with the S&P 500 |
| Records | Theses, levels, breakers, research, calls, watchlists |
| Scheduler | One clock. Each job runs a built-in function, starts an agent, or hands the Telegram bot a task |
| Agent runner | Starts agents through a queue. Team size and the number running at once are settings (default 3) |
| Events | What happened, and which alerts go out |
| Rules | Pre-approved trades inside your limits, with a kill switch |
| Health | One view of every job, source, login and model |
| Config | Settings, secrets, client keys |

Kept out of the core for now: research logic and prompts, message content and timing, strategies, the desktop wrapper, backtesting.

## Rules the design keeps

- Code computes every number. Models read and write text.
- Warnings inform. They never block your own orders.
- One clear yes approves one exact trade. In Telegram, that yes is an Approve button.
- No silent failures. Every job run is recorded.
- Expected states are not alerts: weekends, broker maintenance, market closed.
- Only one path reaches the broker.

## Stack

- Core: **Rust** (tokio, axum, sqlx), one binary: `woden serve` runs the service, the same binary is the `woden` CLI.
- Heavy Python libraries, if ever needed, run as separate worker processes the core starts.
- Database: Postgres + TimescaleDB.
- Web app: SvelteKit, built to static files and embedded in the binary. A desktop app (Tauri) can wrap the same UI later.
- Install: native (no Docker), lean memory budget, one installer.

## Build order

1. Data engine
2. AI research
3. AI trading
