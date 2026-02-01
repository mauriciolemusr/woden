# Woden Trading Assistant - Architecture Reference

> **Status:** All 31 deliverables complete. See [COMPLETED.md](./COMPLETED.md) for implementation details.

---

## Executive Summary

Woden is an AI-powered trading assistant that uses Claude API to analyze markets, propose trades via WhatsApp/Discord/Telegram, and execute on E*Trade after human confirmation. It features a self-evolving persona that learns from trade outcomes.

### Core Flow
```
Market Data → Claude Analyzes → Proposes Trade → User Confirms via Phone → Executes on E*Trade → Logs & Learns → Persona Evolves
```

### Key Decisions
- **AI Backend**: Claude API (claude-sonnet-4-20250514)
- **Broker**: E*Trade with OAuth 1.0a
- **Primary Messaging**: WhatsApp (Baileys) + Discord + Telegram
- **Trading Style**: Swing trading (days-to-weeks)
- **Modes**: Supervised (human confirms), Paper (simulated), Live (real money)
- **UI**: Next.js with Bloomberg terminal/hacker aesthetic
- **Database**: PostgreSQL 16 with SQLAlchemy 2.0

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           WODEN SYSTEM ARCHITECTURE                          │
└─────────────────────────────────────────────────────────────────────────────┘

┌──────────────────┐     ┌──────────────────┐     ┌──────────────────┐
│   TERMINAL UI    │     │  MESSAGING HUB   │     │    SCHEDULER     │
│   (Next.js)      │     │  (TypeScript)    │     │    (Cron)        │
│   Port 3000      │     │  Port 18789      │     │                  │
└────────┬─────────┘     └────────┬─────────┘     └────────┬─────────┘
         │                        │                        │
         └────────────────────────┼────────────────────────┘
                                  │
                    ┌─────────────▼─────────────┐
                    │      WODEN BACKEND        │
                    │      (FastAPI)            │
                    │      Port 8765            │
                    ├───────────────────────────┤
                    │  ┌─────────┐ ┌─────────┐  │
                    │  │Coordinator│ │ AI     │  │
                    │  │         │ │ Client  │  │
                    │  └────┬────┘ └────┬────┘  │
                    │       │           │       │
                    │  ┌────▼───────────▼────┐  │
                    │  │   Trading Engine    │  │
                    │  │  ┌───────┐ ┌─────┐  │  │
                    │  │  │Proposals│ │Exec │  │  │
                    │  │  └───────┘ └─────┘  │  │
                    │  └─────────┬───────────┘  │
                    │            │              │
                    │  ┌─────────▼───────────┐  │
                    │  │ ┌────────┐ ┌──────┐ │  │
                    │  │ │ Broker │ │Memory│ │  │
                    │  │ │(ETrade)│ │System│ │  │
                    │  │ └────────┘ └──────┘ │  │
                    │  └─────────────────────┘  │
                    └───────────────────────────┘
                                  │
              ┌───────────────────┼───────────────────┐
              │                   │                   │
     ┌────────▼────────┐ ┌───────▼───────┐ ┌────────▼────────┐
     │   E*Trade API   │ │  Claude API   │ │   PostgreSQL    │
     │   (Broker)      │ │  (Analysis)   │ │   (Database)    │
     └─────────────────┘ └───────────────┘ └─────────────────┘
```

---

## Project Structure

```
woden/
├── backend/                       # Python FastAPI Backend
│   ├── __init__.py
│   ├── main.py                    # FastAPI app + lifespan
│   ├── config.py                  # ConfigManager singleton
│   │
│   ├── api/                       # REST Endpoints
│   │   ├── trade_router.py        # Trade proposals, confirmations
│   │   ├── position_router.py     # Position management
│   │   ├── market_router.py       # Market data, quotes
│   │   ├── auth_router.py         # OAuth flow
│   │   ├── whatsapp_router.py     # WhatsApp proxy
│   │   └── health_router.py       # Health checks
│   │
│   ├── broker/                    # E*Trade Integration
│   │   ├── oauth.py               # OAuth 1.0a manager
│   │   ├── client.py              # E*Trade client wrapper
│   │   ├── orders.py              # Order operations
│   │   ├── accounts.py            # Account operations
│   │   └── token_store.py         # Secure token persistence
│   │
│   ├── market/                    # Market Data
│   │   ├── quotes.py              # Quote fetching + caching
│   │   ├── watchlist.py           # Watchlist management
│   │   ├── indicators.py          # Technical indicators
│   │   ├── scanner.py             # Opportunity scanner
│   │   └── calendar.py            # Market hours/holidays
│   │
│   ├── trading/                   # Trading Engine
│   │   ├── proposal.py            # Trade proposal generation
│   │   ├── confirmation.py        # Confirmation flow
│   │   ├── execution.py           # Order execution
│   │   ├── position_manager.py    # Position tracking
│   │   └── state_machine.py       # Order lifecycle FSM
│   │
│   ├── ai/                        # Claude Integration
│   │   ├── client.py              # Claude API client
│   │   ├── analyst.py             # Market analysis prompts
│   │   ├── prompts.py             # System prompt builder
│   │   └── extractor.py           # Response parsing
│   │
│   ├── persona/                   # Persona System
│   │   ├── manager.py             # Persona loading/evolution
│   │   ├── traits.py              # Trait definitions
│   │   └── snapshot.py            # Persona versioning
│   │
│   ├── evolution/                 # Self-Evolution
│   │   ├── engine.py              # Evolution orchestrator
│   │   ├── reflection.py          # Reflection prompts
│   │   ├── rules.py               # Rule management
│   │   ├── confidence.py          # Confidence scoring
│   │   └── guardrails.py          # Safety limits
│   │
│   ├── memory/                    # Trading Memory
│   │   ├── manager.py             # Memory operations
│   │   ├── journal.py             # Trade journal
│   │   ├── patterns.py            # Pattern recognition
│   │   └── mistakes.py            # Mistake tracking
│   │
│   ├── messaging/                 # Messaging Router
│   │   ├── router.py              # Message routing
│   │   ├── session.py             # Session management
│   │   └── formatters.py          # Message formatters
│   │
│   ├── coordinator/               # Orchestration
│   │   ├── scheduler.py           # Cron scheduler
│   │   ├── trigger.py             # Opportunity triggers
│   │   └── recovery.py            # Crash recovery
│   │
│   ├── database/                  # PostgreSQL Integration
│   │   ├── manager.py             # Connection pool
│   │   ├── models/                # SQLAlchemy ORM models
│   │   └── repositories/          # Data access layer
│   │
│   ├── audit/                     # Audit System
│   │   ├── logger.py              # Structured logging
│   │   └── hash_chain.py          # Trade integrity
│   │
│   ├── models/                    # Pydantic Models
│   │   ├── enums.py               # All enumerations
│   │   ├── trade.py               # TradeProposal, TradeEntry
│   │   ├── order.py               # Order, OrderStatus
│   │   ├── position.py            # Position, Stop
│   │   ├── market.py              # Quote, Indicator
│   │   └── errors.py              # Error types
│   │
│   └── utils/                     # Utilities
│       ├── deduplication.py       # Proposal dedup
│       ├── fuzzy_match.py         # Confirmation matching
│       └── time_utils.py          # Trading time utils
│
├── gateway/                       # TypeScript Messaging Gateway
│   ├── package.json
│   ├── tsconfig.json
│   ├── src/
│   │   ├── index.ts               # Gateway entry
│   │   ├── server.ts              # WebSocket server
│   │   ├── api.ts                 # HTTP API for WhatsApp
│   │   ├── whatsapp/
│   │   │   ├── client.ts          # Baileys wrapper
│   │   │   └── qr.ts              # QR auth handler
│   │   ├── discord/
│   │   │   └── bot.ts             # Discord bot
│   │   ├── telegram/
│   │   │   └── bot.ts             # Telegram bot
│   │   └── types/
│   │       └── messages.ts        # Message types
│   └── dist/
│
├── frontend/                      # Next.js Terminal UI
│   ├── package.json
│   ├── next.config.js
│   ├── src/
│   │   ├── app/                   # App Router pages
│   │   │   ├── layout.tsx
│   │   │   ├── page.tsx           # Dashboard
│   │   │   ├── positions/
│   │   │   ├── history/
│   │   │   ├── proposals/
│   │   │   ├── strategy/
│   │   │   ├── config/
│   │   │   └── logs/
│   │   ├── components/
│   │   │   ├── layout/            # Terminal frame
│   │   │   ├── dashboard/
│   │   │   ├── positions/
│   │   │   ├── history/
│   │   │   ├── proposals/
│   │   │   ├── strategy/
│   │   │   ├── config/            # Settings, OAuth, WhatsApp, Tests
│   │   │   ├── logs/
│   │   │   └── shared/            # Terminal components
│   │   ├── hooks/
│   │   ├── lib/
│   │   ├── stores/
│   │   ├── styles/
│   │   └── types/
│   └── public/
│
├── alembic/                       # Database Migrations
│   ├── versions/
│   └── env.py
│
├── data/                          # Persistent Data
│   ├── config.json
│   ├── tokens/
│   └── state/
│
├── .woden-memory/                 # Trading Memory
│   ├── trades/
│   ├── patterns/
│   ├── decisions/
│   ├── reflections/
│   └── persona/
│       ├── current.yaml
│       ├── rules.yaml
│       └── confidence.yaml
│
├── config/                        # Configuration Files
│   ├── persona.yaml               # Initial persona
│   ├── strategies.yaml            # Strategy definitions
│   └── guardrails.yaml            # Safety limits
│
├── tests/
├── pyproject.toml
├── docker-compose.yml
├── COMPLETED.md                   # Implementation archive
└── README.md
```

---

## Quick Start

```bash
# 1. Start infrastructure
docker-compose up -d postgres

# 2. Run migrations
alembic upgrade head

# 3. Start backend
python -m backend.main --port 8765

# 4. Start gateway
cd gateway && npm start

# 5. Start UI
cd frontend && npm run dev

# 6. Open browser
open http://localhost:3000
```

---

## API Endpoints

### Authentication
- `POST /api/auth/start` - Start OAuth flow
- `POST /api/auth/complete` - Complete with verifier
- `POST /api/auth/refresh` - Refresh tokens
- `POST /api/auth/revoke` - Disconnect

### Trading
- `GET /api/proposals` - List proposals
- `POST /api/proposals/{id}/confirm` - Confirm trade
- `POST /api/proposals/{id}/reject` - Reject trade
- `GET /api/positions` - List positions
- `GET /api/history` - Trade history

### Market
- `GET /api/market/quotes` - Get quotes
- `GET /api/market/watchlist` - Get watchlist
- `POST /api/market/analyze` - Trigger analysis

### Config
- `GET /api/config` - Get configuration
- `POST /api/config` - Update configuration
- `GET /api/health` - Health check

### WhatsApp
- `GET /api/whatsapp/qr` - Get QR code
- `GET /api/whatsapp/status` - Connection status
- `POST /api/whatsapp/disconnect` - Disconnect

---

## WebSocket Events

### Subscribe Topics
- `portfolio` - Account balance, P&L
- `proposals` - Active trade proposals
- `positions` - Open positions
- `history` - Trade history
- `logs` - System logs
- `strategy` - Rules and persona

### Broadcast Events
- `trade.proposed` - New proposal
- `trade.confirmed` - Trade confirmed
- `trade.executed` - Order filled
- `position.update` - Position changed
- `persona.evolved` - Rules updated

---

## Environment Variables

```env
# Database
DATABASE_URL=postgresql+asyncpg://woden:woden@localhost:5432/woden

# E*Trade
ETRADE_CONSUMER_KEY=xxx
ETRADE_CONSUMER_SECRET=xxx
ETRADE_SANDBOX=true

# Claude
ANTHROPIC_API_KEY=sk-xxx
CLAUDE_MODEL=claude-sonnet-4-20250514

# Messaging
DISCORD_BOT_TOKEN=xxx
TELEGRAM_BOT_TOKEN=xxx
WHATSAPP_PHONE_ID=xxx

# Ports
BACKEND_PORT=8765
GATEWAY_PORT=18789
FRONTEND_PORT=3000
```

---

## Agent Implementation Notes

### Broker (E*Trade)
- Uses OAuth 1.0a (not 2.0) - use `authlib`
- Access tokens expire in 2 hours, refresh proactively
- Sandbox URL: `https://apisb.etrade.com`
- Rate limit: 2 requests/second

### Market Data
- Use `cachetools.TTLCache` for quotes (30s TTL)
- E*Trade batch quotes: up to 50 symbols
- Market calendar: `holidays` library for NYSE

### Trading
- State machine is immutable - transitions return new state
- Confirmation matching: fuzzy ("yes", "y", "confirm")
- Deduplication window: 60 minutes per symbol

### Claude AI
- System prompt injects persona rules + confidence scores
- Parse structured JSON, handle malformed output

### Evolution
- CRITICAL: Guardrails enforced before ANY persona change
- Snapshot persona before every modification
- Human approval for changes exceeding thresholds

### Memory
- Append-only JSONL for trade journal
- Hash chain: each entry includes SHA256 of previous

### Gateway (Baileys)
- Unofficial WhatsApp - handle frequent disconnects
- QR code auth: display in terminal, user scans

### Scheduler
- 9:25 AM market prep, 4:00 PM summary, Friday 5 PM reflection
- Recovery on startup: load pending, sync order status

---

## Manual Testing Checklist

- [ ] Start backend: `python -m backend.main --port 8765`
- [ ] Start gateway: `cd gateway && npm start`
- [ ] Start UI: `cd frontend && npm run dev`
- [ ] Authenticate E*Trade via OAuth flow
- [ ] Connect WhatsApp via QR code
- [ ] Trigger manual analysis for AAPL
- [ ] Verify proposal in UI and WhatsApp
- [ ] Confirm trade via WhatsApp "yes"
- [ ] Verify order in E*Trade sandbox
- [ ] Check trade journal in `.woden-memory/trades/`
- [ ] Test persona evolution
- [ ] Test stop loss trigger
- [ ] Test crash recovery

---

*See [COMPLETED.md](./COMPLETED.md) for full implementation history.*
