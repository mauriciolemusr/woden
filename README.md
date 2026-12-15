<div align="center">

# Woden

**Open-source agentic trading research. Agents find the opportunities. Code does the math. You make the call.**

![Status](https://img.shields.io/badge/status-rebuild%20in%20design-orange)
[![Secret scan](https://github.com/mauriciolemusr/woden/actions/workflows/secret-scan.yml/badge.svg)](https://github.com/mauriciolemusr/woden/actions/workflows/secret-scan.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

</div>

> **Status:** Woden is being rebuilt from scratch. The design of the core service is under way.
> There is nothing to install yet. The earlier generations are in [`archive/`](archive/) with their full history.

## What it is

Woden is a self-hosted system for researching stocks and options with AI agents:

- **Agents research.** They read filings, news and market data, find patterns, and present them in short, plain form.
- **Code does the math.** Prices, P&L, levels and indicators come from code, never from a model.
- **Every idea has a thesis.** Key levels and thesis breakers are tracked, so a dip on a good idea is
  told apart from a broken idea.
- **You decide.** One clear yes places a trade. Pre-approved rules can act only inside limits you set.

You run it on your own server, with your own models, broker and data.

## How it fits together

```mermaid
flowchart LR
  subgraph Server
    CORE["Core service<br/>Python + FastAPI"]
    DB[("Postgres + TimescaleDB")]
    AG["Agents<br/>Claude Code, Antigravity"]
    CORE --- DB
    AG -- "woden CLI" --> CORE
  end
  TG["Telegram bot (Hermes)"] -- API --> CORE
  UI["Web app<br/>SvelteKit, in your browser"] -- API --> CORE
  CORE -- adapters --> BR["Broker: E*TRADE first"]
  CORE -- adapters --> DATA["Data sources"]
```

- **One core service** owns the data, the numbers, the records, the scheduler, the agent queue and the order path.
- **Everything else is a client** of its local API: the Telegram bot, the agents (through the `woden` CLI) and the web app.
- **Plug-ins at the edges:** brokers, data sources, model providers and notifiers.

## Build order

1. **Data engine:** every source behind one interface, stored with source and time, checked for freshness. No AI.
2. **AI research:** persona agents run on schedules and triggers through a queue, and write structured research.
3. **AI trading:** thesis and level monitoring, portfolio help, and pre-approved trades inside your limits.

## Data sources

Woden uses free sources by default: SEC EDGAR, FINRA, US Treasury, Nasdaq Trader symbol files and press-release feeds.
Option chains and quotes come from your broker.

For price history we recommend [yfinance](https://github.com/ranaroussi/yfinance).

> **Warning:** yfinance reads Yahoo Finance, whose terms do not allow automated use, and it can break or be blocked
> without notice. We have used it for months without trouble, but you use it at your own risk.

## Repository layout

| Path | What |
|---|---|
| `archive/woden-v2.7/` | Woden v2 (Feb 2026): FastAPI + Next.js trading assistant |
| `archive/woden-tools/` | woden-tools (Oct to Dec 2026): E*TRADE and market-data tools used by the Woden bot |

The new core lands at the top level as it is built.

## Disclaimer

Woden is research software, not financial advice. Trading stocks and options can lose money, including more than
you put in. You are responsible for every order you place or pre-approve.

## License

[MIT](LICENSE)
