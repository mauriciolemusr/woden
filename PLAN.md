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

---

# Woden Dashboard Redesign

> **Status:** IN PROGRESS
> **Deliverables:** 32-35
> **Tasks:** 24

---

## Overview

Transform Woden from 7 separate tabs into a **unified command center** inspired by Holocron's focused layout and Bloomberg terminal aesthetics.

**Key Changes:**
- 7 tabs → 4 tabs + persistent sidebar
- Add ASCII branding (WODEN logo with Norse runes)
- Add Chat window, Woden Status panel, Sources panel
- Consolidate: Dashboard+Positions+Proposals → COMMAND, History+Strategy → INTEL, Logs → SYSTEM

---

## ASCII Art Logo

```
██╗    ██╗ ██████╗ ██████╗ ███████╗███╗   ██╗
██║    ██║██╔═══██╗██╔══██╗██╔════╝████╗  ██║
██║ █╗ ██║██║   ██║██║  ██║█████╗  ██╔██╗ ██║
██║███╗██║██║   ██║██║  ██║██╔══╝  ██║╚██╗██║
╚███╔███╔╝╚██████╔╝██████╔╝███████╗██║ ╚████║
 ╚══╝╚══╝  ╚═════╝ ╚═════╝ ╚══════╝╚═╝  ╚═══╝
        ᚹ ᛟ ᛞ ᛖ ᚾ  ·  TRADING ASSISTANT
```

---

## New Layout

```
╔═══════════════════════════════════════════════════════════════════════════════╗
║ WODEN TRADING TERMINAL v1.0.0                    [SUPERVISED]  14:40:13 EST   ║
╠═══════════════════════════════════════════════════════════════════════════════╣
║ [1]COMMAND │ [2]INTEL │ [3]SYSTEM │ [4]CONF │ [?]HELP                         ║
╠════════════════╦══════════════════════════════════════════════════════════════╣
║   WODEN LOGO   ║   CONTENT AREA                                               ║
║   + CHAT       ║   COMMAND: Portfolio + Positions + Proposals                 ║
║   SIDEBAR      ║   INTEL:   History + Strategy + Sources                      ║
║                ║   SYSTEM:  Logs + Woden Status                               ║
║                ║   CONF:    (unchanged)                                       ║
╠════════════════╩══════════════════════════════════════════════════════════════╣
║ > READY │ BROKER: ● │ AI: ● │ WS: ● │ Press [?] for help │ vim keys          ║
╚═══════════════════════════════════════════════════════════════════════════════╝
```

---

## Deliverable 32: Sidebar + ASCII Logo

Add persistent left sidebar with WODEN ASCII branding and chat interface.

### Progress Tracker - Deliverable 32

| Task | Description | Status | Verified |
|------|-------------|--------|----------|
| 32.1 | Create Sidebar component with ASCII logo | [x] | [x] |
| 32.2 | Update TerminalFrame for sidebar layout | [x] | [x] |
| 32.3 | Add sidebar state to uiStore | [x] | [x] |
| 32.4 | Create ChatWindow component (UI shell) | [x] | [x] |
| 32.5 | Integrate chat into sidebar | [x] | [x] |
| 32.6 | Add responsive collapse behavior | [x] | [x] |

#### Task 32.1: Create Sidebar component with ASCII logo
**Files:** `frontend/src/components/layout/Sidebar.tsx`
**Test:** Sidebar renders with ASCII art visible

#### Task 32.2: Update TerminalFrame for sidebar layout
**Files:** `frontend/src/components/layout/TerminalFrame.tsx`
**Test:** Layout shows `[Sidebar | Content]` horizontal split

#### Task 32.3: Add sidebar state to uiStore
**Files:** `frontend/src/stores/uiStore.ts`
**Test:** `isSidebarCollapsed` and `sidebarWidth` states work

#### Task 32.4: Create ChatWindow component (UI shell)
**Files:** `frontend/src/components/chat/ChatWindow.tsx`
**Test:** Chat input accepts text, displays messages (mock)

#### Task 32.5: Integrate chat into sidebar
**Files:** `frontend/src/components/layout/Sidebar.tsx`
**Test:** Chat visible below logo in sidebar

#### Task 32.6: Add responsive collapse behavior
**Files:** `frontend/src/components/layout/Sidebar.tsx`
**Test:** Sidebar collapses on screens < 768px

---

## Deliverable 33: Tab Consolidation

Reduce from 7 tabs to 4 tabs with consolidated content.

### Progress Tracker - Deliverable 33

| Task | Description | Status | Verified |
|------|-------------|--------|----------|
| 33.1 | Update TAB_ROUTES to 4 tabs | [x] | [x] |
| 33.2 | Update COMMANDS aliases | [x] | [x] |
| 33.3 | Update TAB_MAP in uiStore | [x] | [x] |
| 33.4 | Update Navigation component | [x] | [x] |
| 33.5 | Create COMMAND page | [x] | [x] |
| 33.6 | Create INTEL page | [x] | [x] |
| 33.7 | Create SYSTEM page | [x] | [x] |
| 33.8 | Update root page to be COMMAND | [x] | [x] |
| 33.9 | Convert old routes to redirects | [x] | [x] |

#### Task 33.1: Update TAB_ROUTES to 4 tabs
**Files:** `frontend/src/hooks/useKeyboardNav.ts`
**Test:** Keys 1-4 navigate to COMMAND/INTEL/SYSTEM/CONF

#### Task 33.2: Update COMMANDS aliases
**Files:** `frontend/src/hooks/useKeyboardNav.ts`
**Test:** `:cmd`, `:intel`, `:sys`, `:conf` commands work

#### Task 33.3: Update TAB_MAP in uiStore
**Files:** `frontend/src/stores/uiStore.ts`
**Test:** Tab state correctly maps to new structure

#### Task 33.4: Update Navigation component
**Files:** `frontend/src/components/layout/Navigation.tsx`
**Test:** Shows 4 tabs with correct labels and shortcuts

#### Task 33.5: Create COMMAND page
**Files:** `frontend/src/app/command/page.tsx`
**Reuses:** PortfolioSummary, PositionsTable, ProposalCard, ActiveProposals, PnLSparkline
**Test:** Page shows portfolio, positions, and proposals

#### Task 33.6: Create INTEL page
**Files:** `frontend/src/app/intel/page.tsx`
**Reuses:** TradeHistoryTable, HistoryStatsPanel, StrategyConfidence, RuleEditor
**Test:** Page shows history and strategy panels

#### Task 33.7: Create SYSTEM page
**Files:** `frontend/src/app/system/page.tsx`
**Reuses:** LogViewer, LogFilter
**Test:** Page shows log stream and filters

#### Task 33.8: Update root page to be COMMAND
**Files:** `frontend/src/app/page.tsx`
**Test:** `/` route shows COMMAND content

#### Task 33.9: Convert old routes to redirects
**Files:** `frontend/src/app/positions/page.tsx`, `frontend/src/app/proposals/page.tsx`, `frontend/src/app/history/page.tsx`, `frontend/src/app/strategy/page.tsx`, `frontend/src/app/logs/page.tsx`
**Test:** Old URLs redirect to new locations

---

## Deliverable 34: New Components

Build WodenStatus, SourcesPanel, and enhance ChatWindow.

### Progress Tracker - Deliverable 34

| Task | Description | Status | Verified |
|------|-------------|--------|----------|
| 34.1 | Create WodenStatus component | [x] | [x] |
| 34.2 | Integrate WodenStatus into SYSTEM page | [x] | [x] |
| 34.3 | Create SourcesPanel component (MVP mockup) | [x] | [x] |
| 34.4 | Integrate SourcesPanel into INTEL page | [x] | [x] |
| 34.5 | Add chat message types to WebSocket types | [x] | [x] |
| 34.6 | Create composite data hooks | [x] | [x] |

#### Task 34.1: Create WodenStatus component
**Files:** `frontend/src/components/status/WodenStatus.tsx`
**Test:** Shows current task, queue, and activity feed

#### Task 34.2: Integrate WodenStatus into SYSTEM page
**Files:** `frontend/src/app/system/page.tsx`
**Test:** Status panel visible alongside logs

#### Task 34.3: Create SourcesPanel component (MVP mockup)
**Files:** `frontend/src/components/sources/SourcesPanel.tsx`
**Test:** Shows static news items and watchlist

#### Task 34.4: Integrate SourcesPanel into INTEL page
**Files:** `frontend/src/app/intel/page.tsx`
**Test:** Sources panel visible in INTEL view

#### Task 34.5: Add chat message types to WebSocket types
**Files:** `frontend/src/types/websocket.ts`
**Test:** ChatMessage and ChatRequest types available

#### Task 34.6: Create composite data hooks
**Files:** `frontend/src/hooks/useCommandPageData.ts`, `frontend/src/hooks/useIntelPageData.ts`, `frontend/src/hooks/useSystemPageData.ts`
**Test:** Hooks return combined store data

---

## Deliverable 35: Polish & Integration

Animations, keyboard navigation, and final touches.

### Progress Tracker - Deliverable 35

| Task | Description | Status | Verified |
|------|-------------|--------|----------|
| 35.1 | Add sidebar slide animation | [x] | [x] |
| 35.2 | Add `:chat` command to focus input | [x] | [x] |
| 35.3 | Add keyboard shortcut for sidebar toggle | [x] | [x] |
| 35.4 | Update HelpOverlay with new shortcuts | [x] | [x] |
| 35.5 | Verify WebSocket subscriptions on new pages | [x] | [x] |
| 35.6 | Final verification pass | [x] | [x] |

#### Task 35.1: Add sidebar slide animation
**Files:** `frontend/src/components/layout/Sidebar.tsx`
**Test:** Smooth collapse/expand transition

#### Task 35.2: Add `:chat` command to focus input
**Files:** `frontend/src/hooks/useKeyboardNav.ts`
**Test:** `:chat` or `:c` focuses chat input

#### Task 35.3: Add keyboard shortcut for sidebar toggle
**Files:** `frontend/src/hooks/useKeyboardNav.ts`
**Test:** Designated key toggles sidebar

#### Task 35.4: Update HelpOverlay with new shortcuts
**Files:** `frontend/src/components/shared/HelpOverlay.tsx`
**Test:** Help shows updated keyboard shortcuts

#### Task 35.5: Verify WebSocket subscriptions on new pages
**Files:** `frontend/src/app/command/page.tsx`, `frontend/src/app/intel/page.tsx`, `frontend/src/app/system/page.tsx`
**Test:** Real-time updates work on all pages

#### Task 35.6: Final verification pass
**Test:** Run full verification checklist (see below)

---

## Verification Checklist

Run after all tasks complete:

```bash
cd frontend && npm run dev
```

- [ ] App starts without errors
- [ ] Tab 1 (COMMAND) shows portfolio + positions + proposals
- [ ] Tab 2 (INTEL) shows history + strategy + sources
- [ ] Tab 3 (SYSTEM) shows logs + woden status
- [ ] Tab 4 (CONF) unchanged
- [ ] Keyboard `1-4` navigates tabs
- [ ] Keyboard `h/l` cycles tabs
- [ ] Keyboard `:cmd`, `:intel`, `:sys`, `:conf` work
- [ ] Old routes `/positions`, `/proposals`, etc. redirect
- [ ] Sidebar shows ASCII logo
- [ ] Chat input accepts text
- [ ] Sidebar collapses on mobile (<768px)
- [ ] WebSocket connections work (check console)
- [ ] Vim navigation (j/k) works in lists

---

## Component Reuse Map

| Existing Component | Location | Target Page |
|-------------------|----------|-------------|
| PortfolioSummary | `components/dashboard/` | COMMAND |
| ActiveProposals | `components/dashboard/` | COMMAND |
| PnLSparkline | `components/dashboard/` | COMMAND |
| PositionsTable | `components/positions/` | COMMAND |
| ProposalCard | `components/proposals/` | COMMAND |
| ProposalDetail | `components/proposals/` | COMMAND |
| TradeHistoryTable | `components/history/` | INTEL |
| HistoryStatsPanel | `components/history/` | INTEL |
| CumulativePnLChart | `components/history/` | INTEL |
| RuleEditor | `components/strategy/` | INTEL |
| StrategyConfidence | `components/strategy/` | INTEL |
| LogViewer | `components/logs/` | SYSTEM |
| LogFilter | `components/logs/` | SYSTEM |

---

## Deliverable 36: WhatsApp QR Fix

Fix WhatsApp QR code not displaying (503 error) when connecting via the Config page.

### Progress Tracker - Deliverable 36

| Task | Description | Status | Verified |
|------|-------------|--------|----------|
| 36.1 | Add WHATSAPP_ENABLED=true to docker-compose | [x] | [x] |
| 36.2 | Make /api/whatsapp/qr return 200 when disabled | [x] | [x] |
| 36.3 | Add WHATSAPP_ENABLED to .env.example | [x] | [x] |

#### Task 36.1: Add WHATSAPP_ENABLED=true to docker-compose
**Files:** `docker-compose.yml`
**Description:** Add `WHATSAPP_ENABLED=true` to the gateway service environment variables so the WhatsApp client is initialized on startup.
**Test:** Gateway logs show "WhatsApp client initialized" on startup

#### Task 36.2: Make /api/whatsapp/qr return 200 when disabled
**Files:** `gateway/src/api.ts`
**Description:** Change the /api/whatsapp/qr endpoint to return 200 with `{ hasQR: false, enabled: false, status: 'disabled' }` when WhatsApp is not enabled, instead of returning 503. This makes the API consistent with /api/whatsapp/status.
**Test:** When WHATSAPP_ENABLED=false, GET /api/whatsapp/qr returns 200 with hasQR: false

#### Task 36.3: Add WHATSAPP_ENABLED to .env.example
**Files:** `.env.example`
**Description:** Document the WHATSAPP_ENABLED environment variable in .env.example under the Messaging section.
**Test:** .env.example contains WHATSAPP_ENABLED documentation

---

## Future Scope (Not in this plan)

- Backend chat endpoint (AI responses)
- Sources API integrations (news, SEC, sentiment)
- Woden Status real-time updates
- Chat history persistence

## Deliverable 37: Config Persistence - Database Tables


### Progress Tracker - Deliverable 37
| Task | Status | Verified |
|------|--------|----------|
| 37.1 Create SystemSetting SQLAlchemy model wi | [x] | [x] |
| 37.2 Create Alembic migration 003 for system_ | [x] | [x] |
| 37.3 Create SettingsRepository with get, set, | [x] | [x] |
| 37.4 Add encryption utilities for sensitive c | [x] | [x] |
| 37.5 Update ConfigManager to load from DB on  | [x] | [x] |
| 37.6 Update config_router PUT endpoint to use | [x] | [x] |

---

### Task 37.1: Create SystemSetting SQLAlchemy model with key, value (encrypted), category, is_sensitive columns
**Files:** `backend/database/models/settings.py`, `backend/database/models/__init__.py`

**Description:**
Create SystemSetting SQLAlchemy model with key, value (encrypted), category, is_sensitive columns

**Test Case:**
```
Model imports correctly, has all required columns with proper types
```

---

### Task 37.2: Create Alembic migration 003 for system_settings table
**Files:** `alembic/versions/003_system_settings.py`

**Description:**
Create Alembic migration 003 for system_settings table

**Test Case:**
```
alembic upgrade head creates system_settings table successfully
```

---

### Task 37.3: Create SettingsRepository with get, set, get_by_category, delete methods
**Files:** `backend/database/repositories/settings_repository.py`

**Description:**
Create SettingsRepository with get, set, get_by_category, delete methods

**Test Case:**
```
Can CRUD settings with encryption for sensitive values
```

---

### Task 37.4: Add encryption utilities for sensitive config values using SECRET_KEY
**Files:** `backend/utils/encryption.py`

**Description:**
Add encryption utilities for sensitive config values using SECRET_KEY

**Test Case:**
```
encrypt/decrypt functions work with Fernet using SECRET_KEY from env
```

---

### Task 37.5: Update ConfigManager to load from DB on startup and persist on set()
**Files:** `backend/config.py`

**Description:**
Update ConfigManager to load from DB on startup and persist on set()

**Test Case:**
```
Config changes via set() persist to database and survive restart
```

---

### Task 37.6: Update config_router PUT endpoint to use SettingsRepository
**Files:** `backend/api/config_router.py`

**Description:**
Update config_router PUT endpoint to use SettingsRepository

**Test Case:**
```
PUT /api/config/value persists to database
```

---

## Deliverable 38: Config Persistence - Frontend Integration


### Progress Tracker - Deliverable 38
| Task | Status | Verified |
|------|--------|----------|
| 38.1 Add loadConfig() call on config page mou | [x] | [x] |
| 38.2 Update saveChanges() to call saveConfig( | [x] | [x] |
| 38.3 Add localStorage caching as fallback for | [x] | [x] |
| 38.4 Add loading states and error handling fo | [x] | [x] |
| 38.5 Add API key validation before save (test | [x] | [x] |

---

### Task 38.1: Add loadConfig() call on config page mount to fetch backend config
**Files:** `frontend/src/app/config/page.tsx`

**Description:**
Add loadConfig() call on config page mount to fetch backend config

**Test Case:**
```
Page load triggers GET /api/config and populates settings
```

---

### Task 38.2: Update saveChanges() to call saveConfig() for backend persistence
**Files:** `frontend/src/stores/configStore.ts`

**Description:**
Update saveChanges() to call saveConfig() for backend persistence

**Test Case:**
```
Save Changes button triggers PUT /api/config/value calls
```

---

### Task 38.3: Add localStorage caching as fallback for offline/quick loads
**Files:** `frontend/src/stores/configStore.ts`

**Description:**
Add localStorage caching as fallback for offline/quick loads

**Test Case:**
```
Settings cached in localStorage, loaded if backend unavailable
```

---

### Task 38.4: Add loading states and error handling for config operations
**Files:** `frontend/src/app/config/page.tsx`, `frontend/src/stores/configStore.ts`

**Description:**
Add loading states and error handling for config operations

**Test Case:**
```
Loading spinner during fetch, error toast on failure
```

---

### Task 38.5: Add API key validation before save (test Claude API connection)
**Files:** `frontend/src/components/config/ApiSettingsSection.tsx`

**Description:**
Add API key validation before save (test Claude API connection)

**Test Case:**
```
Invalid API key shows error, valid key shows success checkmark
```

---

## Deliverable 39: WhatsApp Session Persistence


### Progress Tracker - Deliverable 39
| Task | Status | Verified |
|------|--------|----------|
| 39.1 Create WhatsAppSession model for storing | [x] | [x] |
| 39.2 Add migration for whatsapp_sessions tabl | [x] | [x] |
| 39.3 Update gateway to persist Baileys auth s | [x] | [x] |
| 39.4 Add backend endpoints for WhatsApp sessi | [x] | [x] |

---

### Task 39.1: Create WhatsAppSession model for storing connection state in DB
**Files:** `backend/database/models/whatsapp_session.py`, `backend/database/models/__init__.py`

**Description:**
Create WhatsAppSession model for storing connection state in DB

**Test Case:**
```
Model has phone_number, session_data (encrypted), connected_at, last_active columns
```

---

### Task 39.2: Add migration for whatsapp_sessions table
**Files:** `alembic/versions/004_whatsapp_sessions.py`

**Description:**
Add migration for whatsapp_sessions table

**Test Case:**
```
alembic upgrade head creates whatsapp_sessions table
```

---

### Task 39.3: Update gateway to persist Baileys auth state to backend API
**Files:** `gateway/src/whatsapp/client.ts`

**Description:**
Update gateway to persist Baileys auth state to backend API

**Test Case:**
```
WhatsApp reconnects automatically after gateway restart
```

---

### Task 39.4: Add backend endpoints for WhatsApp session CRUD
**Files:** `backend/api/whatsapp_router.py`

**Description:**
Add backend endpoints for WhatsApp session CRUD

**Test Case:**
```
GET/POST /api/whatsapp/session endpoints work
```

---

## Deliverable 40: Woden Memory System (OpenClaw-inspired)


### Progress Tracker - Deliverable 40
| Task | Status | Verified |
|------|--------|----------|
| 40.1 Create TradingMemory model for long-term | [x] | [x] |
| 40.2 Create DailyTradingLog model for session | [x] | [x] |
| 40.3 Add migration for trading_memory and dai | [x] | [x] |
| 40.4 Create MemoryRepository with write, sear | [x] | [x] |
| 40.5 Create memory API endpoints for Woden to | [x] | [x] |
| 40.6 Integrate memory into Claude prompts - i | [x] | [x] |
| 40.7 Add memory write triggers for trade deci | [x] | [x] |
| 40.8 Create daily log flush on session end (p | [x] | [x] |

---

### Task 40.1: Create TradingMemory model for long-term persistent facts and decisions
**Files:** `backend/database/models/trading_memory.py`

**Description:**
Create TradingMemory model for long-term persistent facts and decisions

**Test Case:**
```
Model has category (decision/pattern/preference), content, embedding vector, created_at
```

---

### Task 40.2: Create DailyTradingLog model for session-scoped daily notes
**Files:** `backend/database/models/daily_log.py`

**Description:**
Create DailyTradingLog model for session-scoped daily notes

**Test Case:**
```
Model has date, entries (JSONB array), summary columns
```

---

### Task 40.3: Add migration for trading_memory and daily_logs tables with pgvector
**Files:** `alembic/versions/005_woden_memory.py`

**Description:**
Add migration for trading_memory and daily_logs tables with pgvector

**Test Case:**
```
Tables created with vector column for semantic search
```

---

### Task 40.4: Create MemoryRepository with write, search (hybrid BM25+vector), get_daily methods
**Files:** `backend/database/repositories/memory_repository.py`

**Description:**
Create MemoryRepository with write, search (hybrid BM25+vector), get_daily methods

**Test Case:**
```
Can write memories and search semantically
```

---

### Task 40.5: Create memory API endpoints for Woden to read/write memories
**Files:** `backend/api/memory_router.py`

**Description:**
Create memory API endpoints for Woden to read/write memories

**Test Case:**
```
POST /api/memory/write and GET /api/memory/search work
```

---

### Task 40.6: Integrate memory into Claude prompts - inject relevant memories into system prompt
**Files:** `backend/ai/prompts.py`

**Description:**
Integrate memory into Claude prompts - inject relevant memories into system prompt

**Test Case:**
```
Claude receives relevant past decisions in context
```

---

### Task 40.7: Add memory write triggers for trade decisions and user preferences
**Files:** `backend/trading/confirmation.py`, `backend/ai/analyst.py`

**Description:**
Add memory write triggers for trade decisions and user preferences

**Test Case:**
```
Confirmed trades and expressed preferences auto-persist to memory
```

---

### Task 40.8: Create daily log flush on session end (pre-compaction pattern)
**Files:** `backend/memory/manager.py`

**Description:**
Create daily log flush on session end (pre-compaction pattern)

**Test Case:**
```
Active context flushed to daily log before session ends
```

---

## Deliverable 41: Database Schema Audit & Missing Tables


### Progress Tracker - Deliverable 41
| Task | Status | Verified |
|------|--------|----------|
| 41.1 Audit all data elements in frontend/back | [x] | [x] |
| 41.2 Create NotificationPreferences model for | [x] | [x] |
| 41.3 Create TradingSession model for tracking | [x] | [x] |
| 41.4 Add migration for notification_preferenc | [x] | [x] |
| 41.5 Update relevant routers to use new model | [x] | [x] |

---

### Task 41.1: Audit all data elements in frontend/backend and verify DB coverage
**Files:** `docs/schema_audit.md`

**Description:**
Audit all data elements in frontend/backend and verify DB coverage

**Test Case:**
```
Document lists all data types and their persistence status
```

---

### Task 41.2: Create NotificationPreferences model for user notification settings
**Files:** `backend/database/models/notification_prefs.py`

**Description:**
Create NotificationPreferences model for user notification settings

**Test Case:**
```
Model has channels (whatsapp/discord/telegram), enabled flags, quiet hours
```

---

### Task 41.3: Create TradingSession model for tracking active trading sessions
**Files:** `backend/database/models/trading_session.py`

**Description:**
Create TradingSession model for tracking active trading sessions

**Test Case:**
```
Model has start_time, end_time, mode (supervised/paper/live), stats
```

---

### Task 41.4: Add migration for notification_preferences and trading_sessions tables
**Files:** `alembic/versions/006_additional_tables.py`

**Description:**
Add migration for notification_preferences and trading_sessions tables

**Test Case:**
```
alembic upgrade head creates both tables
```

---

### Task 41.5: Update relevant routers to use new models
**Files:** `backend/api/config_router.py`, `backend/coordinator/scheduler.py`

**Description:**
Update relevant routers to use new models

**Test Case:**
```
Notification prefs and session data persist across restarts
```

---
