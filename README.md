# Woden

Autonomous trading agent built on Claude. Runs locally, trades on E*Trade, talks to you on Telegram. Real money.

## What it does

Woden watches markets on a heartbeat loop, builds conviction through a research pipeline, proposes trades, and executes after you confirm. He maintains his own memory, tracks his mistakes, and adjusts.

```
Heartbeat Loop → Market Scan → Research → Signal Score → Trade Proposal → You Confirm → E*Trade Executes
```

## Stack

| Layer | Tech | Port |
|-------|------|------|
| Backend | FastAPI + Claude tool_use | 8765 |
| Frontend | Next.js | 3000 |
| Gateway | TypeScript (Telegram) | 18789 |
| Broker | E*Trade OAuth | - |
| Data | FMP, Ollama (Ravens) | - |

Everything runs in Docker. Nothing is deployed to the web.

## Setup

```bash
cp .env.example .env
# Fill in: ANTHROPIC_API_KEY, ETRADE keys, TELEGRAM_BOT_TOKEN, FMP_API_KEY
docker compose up --build -d
```

Frontend at `http://localhost:3000`.

## How it works

**Heartbeat** — Scheduled cycles (morning scan, position checks, EOD review, weekend research) run automatically. Frequency adapts to VIX.

**Ravens** — 16 scanning agents running on Ollama Cloud (Qwen, $0/call). Each has a persona and sector focus. Convergence (multiple ravens flagging the same ticker) surfaces candidates.

**Conviction Pipeline** — Tickers move through stages: `SCOUTED → RESEARCHED → THESIS_FORMED → VERIFIED → READY_TO_TRADE`. Stage gates enforce rigor before capital gets deployed.

**Signal Score** — Quantitative 0-100 score from technicals, regime, flow, insiders, catalyst, ravens. Must hit 60+ to trade.

**Mimir** — Second-eyes system. Debate mode (Sonnet, cheap) and stress test mode (Opus, thorough) challenge the thesis before execution.

**Sentinel** — Polls prices every 2 minutes. Fires alerts on stops, targets, breakouts, pipeline triggers. Wakes Woden for urgent action.

**Regime Model** — HMM classifying market as calm_trend, mean_reversion, or volatile. Sizes positions accordingly (40% / 25% / 20%).

**Memory** — Woden reads and writes his own `.md` files: watchlist, positions, strategy, mistakes, goals. Continuity across sessions.

## Project structure

```
backend/
  ai/           # Agent loop, Claude client, prompts, tool definitions
  broker/       # E*Trade OAuth + order execution
  heartbeat/    # Scheduler, runner, sentinel, contexts
  ravens/       # Ollama-based scanning network
  ml/           # Regime model, Monte Carlo, calibration
  trading/      # Approval gate
  market/       # Calendar, quotes
frontend/       # Next.js conversation UI
gateway/        # Telegram bot (TypeScript)
data/
  woden_memory/ # Woden's self-managed memory files
  ravens/       # Raven personas and config
```

## Trading rules

- Every trade requires explicit confirmation (Telegram or web UI)
- Signal score >= 60 required, no override
- Position sizing gated by regime
- Hard dollar cap in code
- Stocks + simple options (calls/puts)

## License

MIT

---

Built with ❤️ by Mauricio and Claude.
