# Woden Trading Assistant - Complete Implementation Plan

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
     │   E*Trade API   │ │  Claude API   │ │  .woden-memory  │
     │   (Broker)      │ │  (Analysis)   │ │  (Persistence)  │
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
│   │   │   ├── config/
│   │   │   ├── logs/
│   │   │   └── shared/            # Terminal components
│   │   ├── hooks/
│   │   ├── lib/
│   │   ├── stores/
│   │   ├── styles/
│   │   └── types/
│   └── public/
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
└── README.md
```

---

## Deliverables & Tasks

### Deliverable 1: Foundation Layer
**Goal**: Project setup, data models, configuration

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 1.1 | Create project structure and pyproject.toml | None | A |
| 1.2 | Implement all enums (OrderStatus, TradingMode, etc.) in `models/enums.py` | None | A |
| 1.3 | Implement ConfigManager singleton in `config.py` | None | A |
| 1.4 | Implement TradeProposal, TradeEntry models in `models/trade.py` | 1.2 | A |
| 1.5 | Implement Order, OrderFill models in `models/order.py` | 1.2 | A |
| 1.6 | Implement Position, StopMonitor models in `models/position.py` | 1.2 | A |
| 1.7 | Implement Quote, Watchlist models in `models/market.py` | 1.2 | A |
| 1.8 | Implement error types and catalog in `models/errors.py` | 1.2 | A |

---

### Deliverable 2: E*Trade Broker Integration
**Goal**: OAuth authentication and order execution with E*Trade

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 2.1 | Implement OAuth 1.0a flow in `broker/oauth.py` | 1.3 | B |
| 2.2 | Implement secure token store in `broker/token_store.py` (encryption, keyring) | 1.3 | B |
| 2.3 | Implement E*Trade client wrapper in `broker/client.py` (rate limiting) | 2.1, 2.2 | B |
| 2.4 | Implement account operations in `broker/accounts.py` | 2.3 | B |
| 2.5 | Implement order operations in `broker/orders.py` (preview, place, status) | 2.3 | B |
| 2.6 | Implement auth router API endpoints in `api/auth_router.py` | 2.1 | B |
| 2.7 | Write integration tests for E*Trade sandbox | 2.5 | B |

---

### Deliverable 3: Market Data System
**Goal**: Real-time quotes, technical indicators, opportunity scanning

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 3.1 | Implement quote provider with caching in `market/quotes.py` | 2.3 | C |
| 3.2 | Implement watchlist management in `market/watchlist.py` | 1.7 | C |
| 3.3 | Implement technical indicators (RSI, MACD, SMA) in `market/indicators.py` | 3.1 | C |
| 3.4 | Implement market calendar (holidays, hours) in `market/calendar.py` | None | C |
| 3.5 | Implement opportunity scanner in `market/scanner.py` | 3.1, 3.3, 3.4 | C |
| 3.6 | Implement market router API endpoints in `api/market_router.py` | 3.1, 3.2, 3.3 | C |

---

### Deliverable 4: Trading Engine
**Goal**: Order lifecycle, confirmation flow, position management

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 4.1 | Implement order state machine in `trading/state_machine.py` | 1.2 | D |
| 4.2 | Implement trade proposal generation in `trading/proposal.py` | 1.4, 4.1 | D |
| 4.3 | Implement confirmation flow in `trading/confirmation.py` | 4.2 | D |
| 4.4 | Implement order execution in `trading/execution.py` | 2.5, 4.1, 4.3 | D |
| 4.5 | Implement position manager with stop monitoring in `trading/position_manager.py` | 1.6, 2.5 | D |
| 4.6 | Implement fuzzy match for confirmations in `utils/fuzzy_match.py` | None | D |
| 4.7 | Implement proposal deduplication in `utils/deduplication.py` | 4.2 | D |
| 4.8 | Implement trade router API endpoints in `api/trade_router.py` | 4.2, 4.3 | D |
| 4.9 | Implement position router API endpoints in `api/position_router.py` | 4.5 | D |

---

### Deliverable 5: Claude AI Integration
**Goal**: Market analysis, trade reasoning, response parsing

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 5.1 | Implement Claude API client with retry in `ai/client.py` | 1.3 | E |
| 5.2 | Implement system prompt builder in `ai/prompts.py` | None | E |
| 5.3 | Implement market analyst prompts in `ai/analyst.py` | 5.1, 5.2 | E |
| 5.4 | Implement response extractor in `ai/extractor.py` | None | E |
| 5.5 | Create initial system prompt template in `prompts/system.md` | None | E |

---

### Deliverable 6: Persona & Evolution System
**Goal**: Self-evolving trading persona with guardrails

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 6.1 | Define persona traits schema in `persona/traits.py` | None | F |
| 6.2 | Implement persona manager in `persona/manager.py` | 6.1 | F |
| 6.3 | Implement persona snapshotting in `persona/snapshot.py` | 6.2 | F |
| 6.4 | Implement confidence scoring in `evolution/confidence.py` | None | F |
| 6.5 | Implement rule management in `evolution/rules.py` | 6.1 | F |
| 6.6 | Implement reflection prompts in `evolution/reflection.py` | 5.1, 5.2 | F |
| 6.7 | Implement evolution guardrails in `evolution/guardrails.py` | None | F |
| 6.8 | Implement evolution engine in `evolution/engine.py` | 6.4, 6.5, 6.6, 6.7 | F |
| 6.9 | Create initial persona config in `config/persona.yaml` | 6.1 | F |
| 6.10 | Create guardrails config in `config/guardrails.yaml` | 6.7 | F |

---

### Deliverable 7: Memory System
**Goal**: Trade journal, pattern recognition, mistake tracking

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 7.1 | Implement memory manager in `memory/manager.py` | 1.3 | G |
| 7.2 | Implement trade journal in `memory/journal.py` | 1.4, 7.1 | G |
| 7.3 | Implement pattern recognition in `memory/patterns.py` | 7.2 | G |
| 7.4 | Implement mistake tracking in `memory/mistakes.py` | 7.2 | G |
| 7.5 | Implement audit hash chain in `audit/hash_chain.py` | 7.2 | G |
| 7.6 | Implement structured audit logger in `audit/logger.py` | None | G |

---

### Deliverable 8: Messaging Gateway
**Goal**: WhatsApp, Discord, Telegram integration via TypeScript gateway

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 8.1 | Set up TypeScript project structure for gateway | None | H |
| 8.2 | Implement WebSocket server in `gateway/src/server.ts` | 8.1 | H |
| 8.3 | Implement WhatsApp client (Baileys) in `gateway/src/whatsapp/client.ts` | 8.2 | H |
| 8.4 | Implement WhatsApp QR auth in `gateway/src/whatsapp/qr.ts` | 8.3 | H |
| 8.5 | Implement Discord bot in `gateway/src/discord/bot.ts` | 8.2 | H |
| 8.6 | Implement Telegram bot in `gateway/src/telegram/bot.ts` | 8.2 | H |
| 8.7 | Define message types in `gateway/src/types/messages.ts` | None | H |
| 8.8 | Implement message routing in backend `messaging/router.py` | 8.2, 8.7 | H |
| 8.9 | Implement session management in `messaging/session.py` | 8.8 | H |
| 8.10 | Implement message formatters in `messaging/formatters.py` | None | H |

---

### Deliverable 9: Coordinator & Scheduler
**Goal**: Task orchestration, cron scheduling, crash recovery

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 9.1 | Implement cron scheduler in `coordinator/scheduler.py` | 3.4 | I |
| 9.2 | Implement opportunity triggers in `coordinator/trigger.py` | 3.5, 5.3 | I |
| 9.3 | Implement crash recovery in `coordinator/recovery.py` | 4.1, 4.5 | I |
| 9.4 | Implement error recovery system in `coordinator/error_recovery.py` | 1.8 | I |
| 9.5 | Implement health check router in `api/health_router.py` | None | I |

---

### Deliverable 10: FastAPI Application
**Goal**: Application entry point with ordered startup/shutdown

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 10.1 | Implement FastAPI lifespan in `main.py` | 2.3, 3.1, 5.1, 8.8, 9.1 | J |
| 10.2 | Wire all routers and dependencies | All API routers | J |
| 10.3 | Implement WebSocket endpoint for UI | 10.1 | J |
| 10.4 | Create docker-compose.yml for services | 10.1, 8.1 | J |

---

### Deliverable 11: Terminal UI - Foundation
**Goal**: Next.js setup with terminal theming

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 11.1 | Set up Next.js 14 project with TypeScript | None | K |
| 11.2 | Configure terminal CSS theme (colors, fonts) in `styles/` | 11.1 | K |
| 11.3 | Implement TerminalFrame layout component | 11.2 | K |
| 11.4 | Implement Header, Navigation, StatusBar | 11.3 | K |
| 11.5 | Implement shared terminal components (TerminalText, TerminalTable, etc.) | 11.2 | K |
| 11.6 | Implement WebSocket client hook in `hooks/useWebSocket.ts` | 11.1 | K |
| 11.7 | Define WebSocket message types in `types/websocket.ts` | None | K |
| 11.8 | Implement Zustand stores (portfolio, proposals, UI) | 11.1 | K |

---

### Deliverable 12: Terminal UI - Core Views
**Goal**: Dashboard, Positions, History views

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 12.1 | Implement Dashboard page with PortfolioSummary | 11.4, 11.6 | L |
| 12.2 | Implement ActiveProposals widget | 12.1 | L |
| 12.3 | Implement RecentTrades ticker | 12.1 | L |
| 12.4 | Implement SystemStatus indicators | 12.1 | L |
| 12.5 | Implement P&L sparkline chart (ASCII) | 12.1 | L |
| 12.6 | Implement Positions page with PositionsTable | 11.4, 11.5 | L |
| 12.7 | Implement Position signals/alerts panel | 12.6 | L |
| 12.8 | Implement Trade History page with filtering | 11.4, 11.5 | L |
| 12.9 | Implement History statistics panel | 12.8 | L |
| 12.10 | Implement cumulative P&L chart | 12.8 | L |

---

### Deliverable 13: Terminal UI - Interactive Features
**Goal**: Proposals, Strategy, Configuration, Logs views

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 13.1 | Implement Proposals page with ProposalCard list | 11.4 | M |
| 13.2 | Implement ProposalDetail with reasoning display | 13.1 | M |
| 13.3 | Implement Confirm/Reject actions with countdown | 13.2 | M |
| 13.4 | Implement Strategy page with rules editor | 11.4 | M |
| 13.5 | Implement confidence score bars | 13.4 | M |
| 13.6 | Implement evolution timeline | 13.4 | M |
| 13.7 | Implement Configuration page | 11.4, 11.5 | M |
| 13.8 | Implement Logs page with real-time stream | 11.4, 11.6 | M |
| 13.9 | Implement log filtering and export | 13.8 | M |

---

### Deliverable 14: Terminal UI - Keyboard Navigation
**Goal**: Vim-style keyboard controls

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 14.1 | Implement useKeyboardNav hook | 11.1 | N |
| 14.2 | Add number key navigation (1-7 for tabs) | 14.1 | N |
| 14.3 | Add vim movement keys (j/k/h/l) | 14.1 | N |
| 14.4 | Add action shortcuts (y/n for confirm/reject) | 14.1, 13.3 | N |
| 14.5 | Implement help overlay (?key) | 14.1 | N |
| 14.6 | Implement command mode (:commands) | 14.1 | N |

---

### Deliverable 15: Integration & Testing
**Goal**: End-to-end integration and testing

| Task ID | Task | Dependencies | Agent |
|---------|------|--------------|-------|
| 15.1 | Write unit tests for state machine | 4.1 | O |
| 15.2 | Write unit tests for confirmation flow | 4.3 | O |
| 15.3 | Write unit tests for memory system | 7.1, 7.2 | O |
| 15.4 | Write unit tests for evolution guardrails | 6.7 | O |
| 15.5 | Write integration tests for E*Trade sandbox | 2.5 | O |
| 15.6 | Write integration tests for full trade lifecycle | 10.1 | O |
| 15.7 | Write E2E tests for UI flows | 12.1, 13.1 | O |

---

## Implementation Phases

### Phase 1: Foundation (Week 1-2)
**Parallel Agents: A, B, C**
- Deliverable 1: Foundation Layer (Agent A)
- Deliverable 2: E*Trade Integration (Agent B)
- Deliverable 3: Market Data System (Agent C)

### Phase 2: Core Backend (Week 3-4)
**Parallel Agents: D, E, F, G**
- Deliverable 4: Trading Engine (Agent D)
- Deliverable 5: Claude AI Integration (Agent E)
- Deliverable 6: Persona & Evolution (Agent F)
- Deliverable 7: Memory System (Agent G)

### Phase 3: Communication (Week 5-6)
**Parallel Agents: H, I, J**
- Deliverable 8: Messaging Gateway (Agent H)
- Deliverable 9: Coordinator & Scheduler (Agent I)
- Deliverable 10: FastAPI Application (Agent J)

### Phase 4: Frontend (Week 7-8)
**Parallel Agents: K, L, M, N**
- Deliverable 11: UI Foundation (Agent K)
- Deliverable 12: Core Views (Agent L)
- Deliverable 13: Interactive Features (Agent M)
- Deliverable 14: Keyboard Navigation (Agent N)

### Phase 5: Integration (Week 9)
**Agent O**
- Deliverable 15: Integration & Testing

---

## Critical Data Models

### OrderStatus State Machine
```
PROPOSED → PENDING_CONFIRMATION → CONFIRMED → SUBMITTED → OPEN → FILLED
                ↓                     ↓           ↓         ↓
             REJECTED              (abort)    FAILED   CANCELLED
                ↓
             EXPIRED
```

### TradeProposal Structure
```python
@dataclass
class TradeProposal:
    id: str                         # Unique proposal ID
    symbol: str
    side: OrderSide                 # BUY | SELL
    order_type: OrderType           # MARKET | LIMIT | STOP
    quantity: int
    limit_price: Optional[Decimal]
    stop_price: Optional[Decimal]

    # Risk management
    stop_loss: StopLoss             # {type, price, percentage}
    take_profit: TakeProfit         # {targets: [{price, pct}]}

    # Analysis
    rationale: TradeRationale       # {thesis, catalysts, risks, confidence}
    entry_price_at_proposal: Decimal

    # Lifecycle
    status: OrderStatus
    trigger_type: TriggerType       # scheduled, price_alert, indicator, manual

    # Timestamps
    created_at: datetime
    expires_at: datetime
    confirmed_at: Optional[datetime]

    # Deduplication
    fingerprint: str                # Hash for dedup detection
    idempotency_key: str            # Prevent duplicate executions
```

### Persona Structure
```yaml
persona:
  name: "Woden"
  version: 1
  traits:
    risk_tolerance: 0.5       # 0-1 scale, constrained by guardrails
    patience: 0.7             # How long to wait for setups
    adaptability: 0.6         # How quickly to adjust to new patterns
    confidence_threshold: 0.7 # Minimum confidence to propose

  trading_style:
    preferred_timeframe: "swing"
    max_positions: 5
    position_size_pct: 0.05
    preferred_sectors: ["tech", "healthcare"]

  rules:
    - id: "rule_001"
      text: "Never risk more than 2% of portfolio on a single trade"
      type: "risk"
      active: true
    - id: "rule_002"
      text: "Always use stop losses - no exceptions"
      type: "risk"
      active: true
    - id: "rule_003"
      text: "No trading in first 15 minutes after market open"
      type: "timing"
      active: true
    - id: "rule_004"
      text: "Cut losses quickly, let winners run"
      type: "execution"
      active: true

  voice:
    communication_style: "direct"
    detail_level: "concise"
    emoji_usage: false
```

### Strategy Confidence Schema
```yaml
strategies:
  momentum_breakout:
    confidence: 0.71
    total_trades: 18
    wins: 12
    losses: 6
    avg_win: 287.50
    avg_loss: -142.30
    profit_factor: 2.01
    last_updated: "2024-01-15T09:42:00Z"

  mean_reversion:
    confidence: 0.78
    total_trades: 18
    wins: 14
    losses: 4
    avg_win: 195.20
    avg_loss: -98.40
    profit_factor: 2.47
    last_updated: "2024-01-15T09:42:00Z"

  support_bounce:
    confidence: 0.71
    total_trades: 14
    wins: 10
    losses: 4
    avg_win: 234.60
    avg_loss: -156.80
    profit_factor: 1.87
    last_updated: "2024-01-14T15:58:00Z"
```

---

## Guardrails Configuration

```yaml
# config/guardrails.yaml

# Evolution Limits - Prevent runaway self-modification
evolution:
  max_confidence_change_per_cycle: 0.1      # Max 10% confidence shift per reflection
  min_trades_before_adjustment: 10          # Need N trades before adjusting strategy
  max_rule_changes_per_week: 3              # Prevent rapid rule churn
  max_trait_change_per_week: 0.15           # Max 15% trait shift per week
  require_human_approval_for_major_changes: true
  major_change_threshold: 0.2               # Changes >20% require approval
  rollback_on_poor_performance: true
  rollback_threshold_pct: -5                # Rollback if -5% since change

# Trading Limits - Prevent excessive risk
trading:
  max_position_size_pct: 0.35               # Max 35% of portfolio per position
  max_daily_loss: 2500                      # Stop trading if hit
  max_drawdown_pct: 0.10                    # Max 10% drawdown
  max_concurrent_positions: 5
  min_confidence_to_propose: 0.65           # Don't propose below 65%
  confirmation_timeout_seconds: 600         # 10 min to confirm
  max_proposals_per_hour: 5                 # Prevent spam

# Persona Bounds - Keep traits within reasonable ranges
persona:
  min_risk_tolerance: 0.2
  max_risk_tolerance: 0.8
  min_confidence_threshold: 0.5
  max_confidence_threshold: 0.9

# Audit Requirements
audit:
  require_hash_chain: true
  log_all_proposals: true
  log_all_reflections: true
  snapshot_persona_on_change: true
```

---

## WebSocket Protocol

### Message Types (Backend → UI)

```typescript
// Portfolio updates
{ type: "portfolio.update", data: { totalValue, cash, dayPnL, dayPnLPercent, openPnL } }

// Position updates
{ type: "position.update", data: { symbol, quantity, currentPrice, pnl, pnlPercent } }
{ type: "position.opened", data: { symbol, quantity, entryPrice, stopLoss, strategy } }
{ type: "position.closed", data: { symbol, exitPrice, pnl, reason } }

// Proposal lifecycle
{ type: "proposal.created", data: { id, symbol, side, quantity, price, confidence, reasoning, expiresAt } }
{ type: "proposal.confirmed", data: { id, confirmedAt } }
{ type: "proposal.rejected", data: { id, rejectedAt, reason } }
{ type: "proposal.expiring", data: { id, remainingSeconds } }

// Trade execution
{ type: "trade.executed", data: { id, symbol, side, quantity, price, pnl, strategy } }

// System status
{ type: "system.status", data: { brokerConnected, claudeConnected, telegramConnected, tradingMode } }
{ type: "system.alert", data: { level, message, source } }

// Activity logs
{ type: "log.entry", data: { level, category, message, timestamp } }

// Persona evolution
{ type: "strategy.update", data: { strategyName, confidence, wins, total } }
{ type: "persona.evolution", data: { type, description, timestamp } }
```

### Message Types (UI → Backend)

```typescript
// Subscriptions
{ type: "subscribe", channels: ["portfolio", "positions", "proposals", "logs"] }
{ type: "unsubscribe", channels: ["logs"] }

// Trade actions
{ type: "confirm_proposal", proposalId: "xxx" }
{ type: "reject_proposal", proposalId: "xxx", reason: "..." }
{ type: "modify_proposal", proposalId: "xxx", modifications: { quantity: 30 } }

// Position actions
{ type: "close_position", positionId: "xxx", percentage: 100 }
{ type: "update_stop", positionId: "xxx", newStop: 148.00 }

// Manual triggers
{ type: "request_analysis", symbol: "AAPL" }
{ type: "trigger_reflection" }
```

---

## Terminal UI Design

### Color Palette
```css
:root {
  --bg-primary: #0a0a0a;           /* Deep black */
  --bg-secondary: #111111;          /* Panel backgrounds */
  --terminal-green: #00ff41;        /* Matrix green - primary */
  --terminal-green-dim: #00cc33;    /* Secondary green */
  --terminal-amber: #ffb000;        /* Bloomberg amber accent */
  --color-profit: #00ff41;          /* Gains */
  --color-loss: #ff3333;            /* Losses */
  --color-warning: #ffcc00;         /* Alerts */
  --text-primary: #e0e0e0;          /* Main text */
  --border-color: #333333;          /* Borders */
  --font-mono: 'Fira Code', 'JetBrains Mono', monospace;
}
```

### Dashboard Layout (ASCII)
```
╔══════════════════════════════════════════════════════════════════════════════════════╗
║ WODEN TRADING TERMINAL v1.0.0                              [SUPERVISED] 09:42:31 EST ║
╠══════════════════════════════════════════════════════════════════════════════════════╣
║ [1]DASH │ [2]POS │ [3]HIST │ [4]PROP │ [5]STRAT │ [6]CONF │ [7]LOGS │ [?]HELP       ║
╠════════════════════════════╦═══════════════════════════════════╦═════════════════════╣
║ PORTFOLIO SUMMARY          ║ ACTIVE PROPOSALS (2)              ║ SYSTEM STATUS       ║
╠════════════════════════════╬═══════════════════════════════════╬═════════════════════╣
║ Total Value: $125,432.18   ║ ┌─────────────────────────────┐   ║ ● E*Trade   CONN    ║
║ Day P&L:     +$1,247.33    ║ │ BUY NVDA 50 @ $892.40      │   ║ ● Claude    READY   ║
║ Day P&L %:   +1.01%        ║ │ Confidence: 78% │ 4:32 rem │   ║ ● WS        STREAM  ║
║ Open P&L:   +$3,892.45     ║ │ [Y]Confirm [N]Reject       │   ║ ● WhatsApp  ACTIVE  ║
╠════════════════════════════╩═══════════════════════════════════╩═════════════════════╣
║ RECENT TRADES                                                                        ║
╠══════════════════════════════════════════════════════════════════════════════════════╣
║ 09:41:22 │ SOLD  │ MSFT  │  25 @ $412.30 │ +$312.50 (+1.2%) │ momentum_breakout     ║
║ 09:38:15 │ BUY   │ GOOGL │  10 @ $151.20 │ OPEN            │ mean_reversion        ║
╠══════════════════════════════════════════════════════════════════════════════════════╣
║ > READY │ Press [?] for help │ vim keys enabled                                     ║
╚══════════════════════════════════════════════════════════════════════════════════════╝
```

### Keyboard Shortcuts
| Key | Action |
|-----|--------|
| `1-7` | Navigate to view (Dashboard, Positions, History, etc.) |
| `j/k` | Move down/up in lists |
| `h/l` | Move left/right, previous/next tab |
| `Enter` | Select/open details |
| `y` | Confirm proposal |
| `n` | Reject proposal |
| `?` | Show help overlay |
| `q` | Close modal/quit |
| `/` | Search |
| `:` | Command mode |

---

## Verification Plan

### Unit Tests
```bash
# Core logic
pytest tests/test_state_machine.py       # Order lifecycle FSM
pytest tests/test_confirmation_flow.py   # Confirmation matching
pytest tests/test_memory_system.py       # Trade journal, patterns
pytest tests/test_guardrails.py          # Evolution limits
pytest tests/test_deduplication.py       # Proposal dedup
```

### Integration Tests
```bash
# External integrations
pytest tests/integration/test_etrade_sandbox.py     # E*Trade OAuth + orders
pytest tests/integration/test_claude_api.py         # Claude analysis
pytest tests/integration/test_trade_lifecycle.py    # Full proposal → execution
pytest tests/integration/test_messaging.py          # WhatsApp/Discord/Telegram
```

### Manual Verification Checklist
1. [ ] Start backend: `python -m backend.main --port 8765`
2. [ ] Start gateway: `cd gateway && npm start`
3. [ ] Start UI: `cd frontend && npm run dev`
4. [ ] Authenticate E*Trade via OAuth flow in UI
5. [ ] Connect WhatsApp via QR code scan
6. [ ] Trigger manual analysis for AAPL via UI
7. [ ] Verify proposal appears in UI and WhatsApp
8. [ ] Confirm trade via WhatsApp message "yes"
9. [ ] Verify order submitted to E*Trade sandbox
10. [ ] Check `.woden-memory/trades/` for journal entry
11. [ ] Wait for weekly reflection trigger
12. [ ] Verify persona evolution logged with guardrails applied
13. [ ] Test stop loss trigger scenario
14. [ ] Test crash recovery (kill backend, restart, verify state restored)

---

## Dependencies

### Python Backend (pyproject.toml)
```toml
[project]
name = "woden"
version = "1.0.0"
requires-python = ">=3.11"

dependencies = [
    # Web framework
    "fastapi>=0.109.0",
    "uvicorn>=0.27.0",
    "websockets>=12.0",

    # AI
    "anthropic>=0.18.0",

    # HTTP client
    "httpx>=0.26.0",

    # Config & serialization
    "pyyaml>=6.0",
    "python-dotenv>=1.0.0",
    "pydantic>=2.0",

    # OAuth & security
    "authlib>=1.3.0",
    "cryptography>=42.0",
    "keyring>=24.0",

    # Scheduling
    "apscheduler>=3.10.0",

    # Utilities
    "fuzzywuzzy>=0.18.0",
    "python-Levenshtein>=0.25.0",
    "holidays>=0.40",
    "cachetools>=5.3.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=7.0",
    "pytest-asyncio>=0.23.0",
    "pytest-cov>=4.0",
    "black>=24.0",
    "ruff>=0.1.0",
]
```

### TypeScript Gateway (package.json)
```json
{
  "name": "woden-gateway",
  "version": "1.0.0",
  "type": "module",
  "engines": { "node": ">=22.0.0" },
  "dependencies": {
    "@whiskeysockets/baileys": "^6.0.0",
    "discord.js": "^14.0.0",
    "telegraf": "^4.0.0",
    "ws": "^8.0.0",
    "winston": "^3.0.0",
    "qrcode-terminal": "^0.12.0"
  },
  "devDependencies": {
    "typescript": "^5.0.0",
    "@types/node": "^20.0.0",
    "@types/ws": "^8.0.0"
  }
}
```

### Frontend (package.json)
```json
{
  "name": "woden-ui",
  "version": "1.0.0",
  "dependencies": {
    "next": "^14.0.0",
    "react": "^18.0.0",
    "react-dom": "^18.0.0",
    "zustand": "^4.0.0",
    "socket.io-client": "^4.0.0",
    "@fontsource/fira-code": "^5.0.0",
    "@fontsource/jetbrains-mono": "^5.0.0"
  },
  "devDependencies": {
    "typescript": "^5.0.0",
    "@types/react": "^18.0.0",
    "tailwindcss": "^3.0.0"
  }
}
```

---

## Agent Implementation Notes

### Agent A (Foundation)
- Create all enums FIRST - every other agent depends on them
- Use Pydantic v2 with `model_validator` for complex validation
- ConfigManager should support dot notation: `config.get("trading.max_position_pct")`

### Agent B (Broker)
- E*Trade uses OAuth 1.0a (not 2.0) - use `authlib` not `requests-oauthlib`
- Access tokens expire in 2 hours, must refresh proactively
- Sandbox URL: `https://apisb.etrade.com`, Prod: `https://api.etrade.com`
- Rate limit: 2 requests/second

### Agent C (Market Data)
- Use `cachetools.TTLCache` for quote caching (30s TTL)
- E*Trade supports batch quotes (up to 50 symbols)
- Market calendar: use `holidays` library for NYSE holidays

### Agent D (Trading)
- State machine must be immutable - transitions return new state copy
- Confirmation matching should be fuzzy (handle "yes", "y", "confirm", "do it")
- Deduplication window: 60 minutes per symbol

### Agent E (Claude)
- Use `claude-sonnet-4-20250514` for analysis (cost-effective)
- System prompt should inject current persona rules and confidence scores
- Parse structured JSON from Claude responses, handle malformed output

### Agent F (Evolution)
- CRITICAL: Guardrails must be enforced before ANY persona/rule change
- Snapshot persona before every modification
- Require human approval for changes exceeding thresholds

### Agent G (Memory)
- Use append-only JSONL for trade journal (never modify)
- Hash chain: each entry includes SHA256 of previous entry
- Pattern recognition runs async after trade close

### Agent H (Gateway)
- Baileys is unofficial WhatsApp - handle frequent disconnects
- QR code auth flow: display in terminal, user scans
- Implement allowlist for message senders

### Agent I (Coordinator)
- Cron jobs: 9:25 AM market prep, 4:00 PM summary, Friday 5 PM reflection
- Recovery on startup: load pending proposals, sync order status with broker

### Agent J (FastAPI)
- Lifespan must have ordered startup/shutdown
- Startup: config → tokens → broker → market → AI → gateway → scheduler
- Shutdown: reverse order with timeouts

### Agent K (UI Foundation)
- Terminal aesthetic is CRITICAL - ASCII borders, monospace, green/amber
- Use CSS custom properties for theming
- WebSocket reconnection with exponential backoff

### Agent L-N (UI Views)
- All data comes via WebSocket, not REST polling
- Keyboard navigation must work without mouse
- Countdown timers for proposal expiry

### Agent O (Testing)
- Mock E*Trade API for unit tests
- Use pytest fixtures for common test data
- Integration tests against sandbox only

---

## Tasks

## Deliverable 1: Foundation Layer

### Progress Tracker - Deliverable 1
| Task | Status | Verified |
|------|--------|----------|
| 1.1 Create project structure and pyproject.toml | [x] | [x] |
| 1.2 Implement all enums (OrderStatus, TradingMode, ErrorCategory... | [x] | [x] |
| 1.3 Implement ConfigManager singleton in `backend/config.py` | [x] | [x] |
| 1.4 Implement TradeProposal, TradeEntry models in `backend/model... | [x] | [x] |
| 1.5 Implement Order, OrderFill models in `backend/models/order.p... | [x] | [x] |
| 1.6 Implement Position, StopMonitor models in `backend/models/po... | [x] | [x] |
| 1.7 Implement Quote, Watchlist models in `backend/models/market.... | [x] | [x] |
| 1.8 Implement error types and catalog in `backend/models/errors.... | [x] | [x] |

---

#### Task 1.1: Create project structure and pyproject.toml
**Description:** Create project structure and pyproject.toml

---

#### Task 1.2: Implement all enums (OrderStatus, TradingMode, ErrorCategory) in `backend/models/enums.py`
**Description:** Implement all enums (OrderStatus, TradingMode, ErrorCategory) in `backend/models/enums.py`

---

#### Task 1.3: Implement ConfigManager singleton in `backend/config.py`
**Description:** Implement ConfigManager singleton in `backend/config.py`

---

#### Task 1.4: Implement TradeProposal, TradeEntry models in `backend/models/trade.py`
**Description:** Implement TradeProposal, TradeEntry models in `backend/models/trade.py`

---

#### Task 1.5: Implement Order, OrderFill models in `backend/models/order.py`
**Description:** Implement Order, OrderFill models in `backend/models/order.py`

---

#### Task 1.6: Implement Position, StopMonitor models in `backend/models/position.py`
**Description:** Implement Position, StopMonitor models in `backend/models/position.py`

---

#### Task 1.7: Implement Quote, Watchlist models in `backend/models/market.py`
**Description:** Implement Quote, Watchlist models in `backend/models/market.py`

---

#### Task 1.8: Implement error types and catalog in `backend/models/errors.py`
**Description:** Implement error types and catalog in `backend/models/errors.py`

---

## Deliverable 2: E*Trade Broker Integration

### Progress Tracker - Deliverable 2
| Task | Status | Verified |
|------|--------|----------|
| 2.1 Implement OAuth 1.0a flow in `backend/broker/oauth.py` | [x] | [ ] |
| 2.2 Implement secure token store in `backend/broker/token_store.... | [x] | [ ] |
| 2.3 Implement E*Trade client wrapper in `backend/broker/client.p... | [x] | [ ] |
| 2.4 Implement account operations in `backend/broker/accounts.py` | [x] | [ ] |
| 2.5 Implement order operations in `backend/broker/orders.py` | [x] | [ ] |
| 2.6 Implement auth router API endpoints in `backend/api/auth_rou... | [x] | [ ] |
| 2.7 Write integration tests for E*Trade sandbox | [x] | [ ] |

---

#### Task 2.1: Implement OAuth 1.0a flow in `backend/broker/oauth.py`
**Description:** Implement OAuth 1.0a flow in `backend/broker/oauth.py`

---

#### Task 2.2: Implement secure token store in `backend/broker/token_store.py`
**Description:** Implement secure token store in `backend/broker/token_store.py`

---

#### Task 2.3: Implement E*Trade client wrapper in `backend/broker/client.py`
**Description:** Implement E*Trade client wrapper in `backend/broker/client.py`

---

#### Task 2.4: Implement account operations in `backend/broker/accounts.py`
**Description:** Implement account operations in `backend/broker/accounts.py`

---

#### Task 2.5: Implement order operations in `backend/broker/orders.py`
**Description:** Implement order operations in `backend/broker/orders.py`

---

#### Task 2.6: Implement auth router API endpoints in `backend/api/auth_router.py`
**Description:** Implement auth router API endpoints in `backend/api/auth_router.py`

---

#### Task 2.7: Write integration tests for E*Trade sandbox
**Description:** Write integration tests for E*Trade sandbox

---

## Deliverable 3: Market Data System

### Progress Tracker - Deliverable 3
| Task | Status | Verified |
|------|--------|----------|
| 3.1 Implement quote provider with caching in `backend/market/quo... | [x] | [x] |
| 3.2 Implement watchlist management in `backend/market/watchlist.... | [x] | [x] |
| 3.3 Implement technical indicators (RSI, MACD, SMA) in `backend/... | [x] | [x] |
| 3.4 Implement market calendar (holidays, hours) in `backend/mark... | [x] | [x] |
| 3.5 Implement opportunity scanner in `backend/market/scanner.py` | [x] | [x] |
| 3.6 Implement market router API endpoints in `backend/api/market... | [x] | [x] |

---

#### Task 3.1: Implement quote provider with caching in `backend/market/quotes.py`
**Description:** Implement quote provider with caching in `backend/market/quotes.py`

---

#### Task 3.2: Implement watchlist management in `backend/market/watchlist.py`
**Description:** Implement watchlist management in `backend/market/watchlist.py`

---

#### Task 3.3: Implement technical indicators (RSI, MACD, SMA) in `backend/market/indicators.py`
**Description:** Implement technical indicators (RSI, MACD, SMA) in `backend/market/indicators.py`

---

#### Task 3.4: Implement market calendar (holidays, hours) in `backend/market/calendar.py`
**Description:** Implement market calendar (holidays, hours) in `backend/market/calendar.py`

---

#### Task 3.5: Implement opportunity scanner in `backend/market/scanner.py`
**Description:** Implement opportunity scanner in `backend/market/scanner.py`

---

#### Task 3.6: Implement market router API endpoints in `backend/api/market_router.py`
**Description:** Implement market router API endpoints in `backend/api/market_router.py`

---

## Deliverable 4: Trading Engine

### Progress Tracker - Deliverable 4
| Task | Status | Verified |
|------|--------|----------|
| 4.1 Implement order state machine in `backend/trading/state_mach... | [ ] | [ ] |
| 4.2 Implement trade proposal generation in `backend/trading/prop... | [ ] | [ ] |
| 4.3 Implement confirmation flow in `backend/trading/confirmation... | [ ] | [ ] |
| 4.4 Implement order execution in `backend/trading/execution.py` | [ ] | [ ] |
| 4.5 Implement position manager with stop monitoring in `backend/... | [ ] | [ ] |
| 4.6 Implement fuzzy match for confirmations in `backend/utils/fu... | [ ] | [ ] |
| 4.7 Implement proposal deduplication in `backend/utils/deduplica... | [ ] | [ ] |
| 4.8 Implement trade router API endpoints in `backend/api/trade_r... | [ ] | [ ] |
| 4.9 Implement position router API endpoints in `backend/api/posi... | [ ] | [ ] |

---

#### Task 4.1: Implement order state machine in `backend/trading/state_machine.py`
**Description:** Implement order state machine in `backend/trading/state_machine.py`

---

#### Task 4.2: Implement trade proposal generation in `backend/trading/proposal.py`
**Description:** Implement trade proposal generation in `backend/trading/proposal.py`

---

#### Task 4.3: Implement confirmation flow in `backend/trading/confirmation.py`
**Description:** Implement confirmation flow in `backend/trading/confirmation.py`

---

#### Task 4.4: Implement order execution in `backend/trading/execution.py`
**Description:** Implement order execution in `backend/trading/execution.py`

---

#### Task 4.5: Implement position manager with stop monitoring in `backend/trading/position_manager.py`
**Description:** Implement position manager with stop monitoring in `backend/trading/position_manager.py`

---

#### Task 4.6: Implement fuzzy match for confirmations in `backend/utils/fuzzy_match.py`
**Description:** Implement fuzzy match for confirmations in `backend/utils/fuzzy_match.py`

---

#### Task 4.7: Implement proposal deduplication in `backend/utils/deduplication.py`
**Description:** Implement proposal deduplication in `backend/utils/deduplication.py`

---

#### Task 4.8: Implement trade router API endpoints in `backend/api/trade_router.py`
**Description:** Implement trade router API endpoints in `backend/api/trade_router.py`

---

#### Task 4.9: Implement position router API endpoints in `backend/api/position_router.py`
**Description:** Implement position router API endpoints in `backend/api/position_router.py`

---

## Deliverable 5: Claude AI Integration

### Progress Tracker - Deliverable 5
| Task | Status | Verified |
|------|--------|----------|
| 5.1 Implement Claude API client with retry in `backend/ai/client... | [x] | [x] |
| 5.2 Implement system prompt builder in `backend/ai/prompts.py` | [x] | [x] |
| 5.3 Implement market analyst prompts in `backend/ai/analyst.py` | [x] | [x] |
| 5.4 Implement response extractor in `backend/ai/extractor.py` | [x] | [x] |
| 5.5 Create initial system prompt template in `config/prompts/sys... | [x] | [x] |

---

#### Task 5.1: Implement Claude API client with retry in `backend/ai/client.py`
**Description:** Implement Claude API client with retry in `backend/ai/client.py`

---

#### Task 5.2: Implement system prompt builder in `backend/ai/prompts.py`
**Description:** Implement system prompt builder in `backend/ai/prompts.py`

---

#### Task 5.3: Implement market analyst prompts in `backend/ai/analyst.py`
**Description:** Implement market analyst prompts in `backend/ai/analyst.py`

---

#### Task 5.4: Implement response extractor in `backend/ai/extractor.py`
**Description:** Implement response extractor in `backend/ai/extractor.py`

---

#### Task 5.5: Create initial system prompt template in `config/prompts/system.md`
**Description:** Create initial system prompt template in `config/prompts/system.md`

---

## Deliverable 6: Persona & Evolution System

### Progress Tracker - Deliverable 6
| Task | Status | Verified |
|------|--------|----------|
| 6.1 Define persona traits schema in `backend/persona/traits.py` | [x] | [x] |
| 6.2 Implement persona manager in `backend/persona/manager.py` | [x] | [x] |
| 6.3 Implement persona snapshotting in `backend/persona/snapshot.... | [x] | [x] |
| 6.4 Implement confidence scoring in `backend/evolution/confidenc... | [x] | [x] |
| 6.5 Implement rule management in `backend/evolution/rules.py` | [x] | [x] |
| 6.6 Implement reflection prompts in `backend/evolution/reflectio... | [x] | [x] |
| 6.7 Implement evolution guardrails in `backend/evolution/guardra... | [x] | [x] |
| 6.8 Implement evolution engine in `backend/evolution/engine.py` | [x] | [x] |

---

#### Task 6.1: Define persona traits schema in `backend/persona/traits.py`
**Description:** Define persona traits schema in `backend/persona/traits.py`

---

#### Task 6.2: Implement persona manager in `backend/persona/manager.py`
**Description:** Implement persona manager in `backend/persona/manager.py`

---

#### Task 6.3: Implement persona snapshotting in `backend/persona/snapshot.py`
**Description:** Implement persona snapshotting in `backend/persona/snapshot.py`

---

#### Task 6.4: Implement confidence scoring in `backend/evolution/confidence.py`
**Description:** Implement confidence scoring in `backend/evolution/confidence.py`

---

#### Task 6.5: Implement rule management in `backend/evolution/rules.py`
**Description:** Implement rule management in `backend/evolution/rules.py`

---

#### Task 6.6: Implement reflection prompts in `backend/evolution/reflection.py`
**Description:** Implement reflection prompts in `backend/evolution/reflection.py`

---

#### Task 6.7: Implement evolution guardrails in `backend/evolution/guardrails.py`
**Description:** Implement evolution guardrails in `backend/evolution/guardrails.py`

---

#### Task 6.8: Implement evolution engine in `backend/evolution/engine.py`
**Description:** Implement evolution engine in `backend/evolution/engine.py`

---

## Deliverable 7: Memory System

### Progress Tracker - Deliverable 7
| Task | Status | Verified |
|------|--------|----------|
| 7.1 Implement memory manager in `backend/memory/manager.py` | [x] | [ ] |
| 7.2 Implement trade journal in `backend/memory/journal.py` | [x] | [ ] |
| 7.3 Implement pattern recognition in `backend/memory/patterns.py... | [x] | [ ] |
| 7.4 Implement mistake tracking in `backend/memory/mistakes.py` | [x] | [ ] |
| 7.5 Implement audit hash chain in `backend/audit/hash_chain.py` | [x] | [ ] |
| 7.6 Implement structured audit logger in `backend/audit/logger.p... | [x] | [ ] |

---

#### Task 7.1: Implement memory manager in `backend/memory/manager.py`
**Description:** Implement memory manager in `backend/memory/manager.py`

---

#### Task 7.2: Implement trade journal in `backend/memory/journal.py`
**Description:** Implement trade journal in `backend/memory/journal.py`

---

#### Task 7.3: Implement pattern recognition in `backend/memory/patterns.py`
**Description:** Implement pattern recognition in `backend/memory/patterns.py`

---

#### Task 7.4: Implement mistake tracking in `backend/memory/mistakes.py`
**Description:** Implement mistake tracking in `backend/memory/mistakes.py`

---

#### Task 7.5: Implement audit hash chain in `backend/audit/hash_chain.py`
**Description:** Implement audit hash chain in `backend/audit/hash_chain.py`

---

#### Task 7.6: Implement structured audit logger in `backend/audit/logger.py`
**Description:** Implement structured audit logger in `backend/audit/logger.py`

---

## Deliverable 8: Messaging Gateway

### Progress Tracker - Deliverable 8
| Task | Status | Verified |
|------|--------|----------|
| 8.1 Set up TypeScript project structure for gateway | [x] | [ ] |
| 8.2 Implement WebSocket server in `gateway/src/server.ts` | [x] | [ ] |
| 8.3 Implement WhatsApp client (Baileys) in `gateway/src/whatsapp... | [x] | [ ] |
| 8.4 Implement WhatsApp QR auth in `gateway/src/whatsapp/qr.ts` | [x] | [ ] |
| 8.5 Implement Discord bot in `gateway/src/discord/bot.ts` | [x] | [ ] |
| 8.6 Implement Telegram bot in `gateway/src/telegram/bot.ts` | [x] | [ ] |
| 8.7 Define message types in `gateway/src/types/messages.ts` | [x] | [ ] |
| 8.8 Implement message routing in `backend/messaging/router.py` | [x] | [ ] |
| 8.9 Implement session management in `backend/messaging/session.p... | [x] | [ ] |
| 8.10 Implement message formatters in `backend/messaging/formatter... | [x] | [ ] |

---

#### Task 8.1: Set up TypeScript project structure for gateway
**Description:** Set up TypeScript project structure for gateway

---

#### Task 8.2: Implement WebSocket server in `gateway/src/server.ts`
**Description:** Implement WebSocket server in `gateway/src/server.ts`

---

#### Task 8.3: Implement WhatsApp client (Baileys) in `gateway/src/whatsapp/client.ts`
**Description:** Implement WhatsApp client (Baileys) in `gateway/src/whatsapp/client.ts`

---

#### Task 8.4: Implement WhatsApp QR auth in `gateway/src/whatsapp/qr.ts`
**Description:** Implement WhatsApp QR auth in `gateway/src/whatsapp/qr.ts`

---

#### Task 8.5: Implement Discord bot in `gateway/src/discord/bot.ts`
**Description:** Implement Discord bot in `gateway/src/discord/bot.ts`

---

#### Task 8.6: Implement Telegram bot in `gateway/src/telegram/bot.ts`
**Description:** Implement Telegram bot in `gateway/src/telegram/bot.ts`

---

#### Task 8.7: Define message types in `gateway/src/types/messages.ts`
**Description:** Define message types in `gateway/src/types/messages.ts`

---

#### Task 8.8: Implement message routing in `backend/messaging/router.py`
**Description:** Implement message routing in `backend/messaging/router.py`

---

#### Task 8.9: Implement session management in `backend/messaging/session.py`
**Description:** Implement session management in `backend/messaging/session.py`

---

#### Task 8.10: Implement message formatters in `backend/messaging/formatters.py`
**Description:** Implement message formatters in `backend/messaging/formatters.py`

---

## Deliverable 9: Coordinator & Scheduler

### Progress Tracker - Deliverable 9
| Task | Status | Verified |
|------|--------|----------|
| 9.1 Implement cron scheduler in `backend/coordinator/scheduler.p... | [x] | [ ] |
| 9.2 Implement opportunity triggers in `backend/coordinator/trigg... | [x] | [ ] |
| 9.3 Implement crash recovery in `backend/coordinator/recovery.py... | [x] | [ ] |
| 9.4 Implement error recovery system in `backend/coordinator/erro... | [x] | [ ] |
| 9.5 Implement health check router in `backend/api/health_router.... | [x] | [ ] |

---

#### Task 9.1: Implement cron scheduler in `backend/coordinator/scheduler.py`
**Description:** Implement cron scheduler in `backend/coordinator/scheduler.py`

---

#### Task 9.2: Implement opportunity triggers in `backend/coordinator/trigger.py`
**Description:** Implement opportunity triggers in `backend/coordinator/trigger.py`

---

#### Task 9.3: Implement crash recovery in `backend/coordinator/recovery.py`
**Description:** Implement crash recovery in `backend/coordinator/recovery.py`

---

#### Task 9.4: Implement error recovery system in `backend/coordinator/error_recovery.py`
**Description:** Implement error recovery system in `backend/coordinator/error_recovery.py`

---

#### Task 9.5: Implement health check router in `backend/api/health_router.py`
**Description:** Implement health check router in `backend/api/health_router.py`

---

## Deliverable 10: FastAPI Application

### Progress Tracker - Deliverable 10
| Task | Status | Verified |
|------|--------|----------|
| 10.1 Implement FastAPI lifespan in `backend/main.py` | [x] | [x] |
| 10.2 Wire all routers and dependencies | [x] | [x] |
| 10.3 Implement WebSocket endpoint for UI | [x] | [x] |
| 10.4 Create docker-compose.yml for services | [x] | [x] |

---

#### Task 10.1: Implement FastAPI lifespan in `backend/main.py`
**Description:** Implement FastAPI lifespan in `backend/main.py`

---

#### Task 10.2: Wire all routers and dependencies
**Description:** Wire all routers and dependencies

---

#### Task 10.3: Implement WebSocket endpoint for UI
**Description:** Implement WebSocket endpoint for UI

---

#### Task 10.4: Create docker-compose.yml for services
**Description:** Create docker-compose.yml for services

---

## Deliverable 11: Terminal UI Foundation

### Progress Tracker - Deliverable 11
| Task | Status | Verified |
|------|--------|----------|
| 11.1 Set up Next.js 14 project with TypeScript | [ ] | [ ] |
| 11.2 Configure terminal CSS theme (colors, fonts) in `frontend/sr... | [ ] | [ ] |
| 11.3 Implement TerminalFrame layout component | [ ] | [ ] |
| 11.4 Implement Header, Navigation, StatusBar components | [ ] | [ ] |
| 11.5 Implement shared terminal components (TerminalText, Terminal... | [ ] | [ ] |
| 11.6 Implement WebSocket client hook in `frontend/src/hooks/useWe... | [ ] | [ ] |
| 11.7 Define WebSocket message types in `frontend/src/types/websoc... | [ ] | [ ] |
| 11.8 Implement Zustand stores (portfolio, proposals, UI) | [ ] | [ ] |

---

#### Task 11.1: Set up Next.js 14 project with TypeScript
**Description:** Set up Next.js 14 project with TypeScript

---

#### Task 11.2: Configure terminal CSS theme (colors, fonts) in `frontend/src/styles/`
**Description:** Configure terminal CSS theme (colors, fonts) in `frontend/src/styles/`

---

#### Task 11.3: Implement TerminalFrame layout component
**Description:** Implement TerminalFrame layout component

---

#### Task 11.4: Implement Header, Navigation, StatusBar components
**Description:** Implement Header, Navigation, StatusBar components

---

#### Task 11.5: Implement shared terminal components (TerminalText, TerminalTable, etc.)
**Description:** Implement shared terminal components (TerminalText, TerminalTable, etc.)

---

#### Task 11.6: Implement WebSocket client hook in `frontend/src/hooks/useWebSocket.ts`
**Description:** Implement WebSocket client hook in `frontend/src/hooks/useWebSocket.ts`

---

#### Task 11.7: Define WebSocket message types in `frontend/src/types/websocket.ts`
**Description:** Define WebSocket message types in `frontend/src/types/websocket.ts`

---

#### Task 11.8: Implement Zustand stores (portfolio, proposals, UI)
**Description:** Implement Zustand stores (portfolio, proposals, UI)

---

## Deliverable 12: Terminal UI Core Views

### Progress Tracker - Deliverable 12
| Task | Status | Verified |
|------|--------|----------|
| 12.1 Implement Dashboard page with PortfolioSummary | [x] | [x] |
| 12.2 Implement ActiveProposals widget | [x] | [x] |
| 12.3 Implement RecentTrades ticker | [x] | [x] |
| 12.4 Implement SystemStatus indicators | [x] | [x] |
| 12.5 Implement P&L sparkline chart (ASCII) | [x] | [x] |
| 12.6 Implement Positions page with PositionsTable | [x] | [x] |
| 12.7 Implement Position signals/alerts panel | [x] | [x] |
| 12.8 Implement Trade History page with filtering | [x] | [x] |
| 12.9 Implement History statistics panel | [x] | [x] |
| 12.10 Implement cumulative P&L chart | [x] | [x] |

---

#### Task 12.1: Implement Dashboard page with PortfolioSummary
**Description:** Implement Dashboard page with PortfolioSummary

---

#### Task 12.2: Implement ActiveProposals widget
**Description:** Implement ActiveProposals widget

---

#### Task 12.3: Implement RecentTrades ticker
**Description:** Implement RecentTrades ticker

---

#### Task 12.4: Implement SystemStatus indicators
**Description:** Implement SystemStatus indicators

---

#### Task 12.5: Implement P&L sparkline chart (ASCII)
**Description:** Implement P&L sparkline chart (ASCII)

---

#### Task 12.6: Implement Positions page with PositionsTable
**Description:** Implement Positions page with PositionsTable

---

#### Task 12.7: Implement Position signals/alerts panel
**Description:** Implement Position signals/alerts panel

---

#### Task 12.8: Implement Trade History page with filtering
**Description:** Implement Trade History page with filtering

---

#### Task 12.9: Implement History statistics panel
**Description:** Implement History statistics panel

---

#### Task 12.10: Implement cumulative P&L chart
**Description:** Implement cumulative P&L chart

---

## Deliverable 13: Terminal UI Interactive Features

### Progress Tracker - Deliverable 13
| Task | Status | Verified |
|------|--------|----------|
| 13.1 Implement Proposals page with ProposalCard list | [x] | [x] |
| 13.2 Implement ProposalDetail with reasoning display | [x] | [x] |
| 13.3 Implement Confirm/Reject actions with countdown | [x] | [x] |
| 13.4 Implement Strategy page with rules editor | [x] | [x] |
| 13.5 Implement confidence score bars | [x] | [x] |
| 13.6 Implement evolution timeline | [x] | [x] |
| 13.7 Implement Configuration page | [ ] | [ ] |
| 13.8 Implement Logs page with real-time stream | [ ] | [ ] |
| 13.9 Implement log filtering and export | [ ] | [ ] |

---

#### Task 13.1: Implement Proposals page with ProposalCard list
**Description:** Implement Proposals page with ProposalCard list

---

#### Task 13.2: Implement ProposalDetail with reasoning display
**Description:** Implement ProposalDetail with reasoning display

---

#### Task 13.3: Implement Confirm/Reject actions with countdown
**Description:** Implement Confirm/Reject actions with countdown

---

#### Task 13.4: Implement Strategy page with rules editor
**Description:** Implement Strategy page with rules editor

---

#### Task 13.5: Implement confidence score bars
**Description:** Implement confidence score bars

---

#### Task 13.6: Implement evolution timeline
**Description:** Implement evolution timeline

---

#### Task 13.7: Implement Configuration page
**Description:** Implement Configuration page

---

#### Task 13.8: Implement Logs page with real-time stream
**Description:** Implement Logs page with real-time stream

---

#### Task 13.9: Implement log filtering and export
**Description:** Implement log filtering and export

---

## Deliverable 14: Terminal UI Keyboard Navigation

### Progress Tracker - Deliverable 14
| Task | Status | Verified |
|------|--------|----------|
| 14.1 Implement useKeyboardNav hook | [x] | [x] |
| 14.2 Add number key navigation (1-7 for tabs) | [x] | [x] |
| 14.3 Add vim movement keys (j/k/h/l) | [x] | [x] |
| 14.4 Add action shortcuts (y/n for confirm/reject) | [x] | [x] |
| 14.5 Implement help overlay (?key) | [x] | [x] |
| 14.6 Implement command mode (:commands) | [x] | [x] |

---

#### Task 14.1: Implement useKeyboardNav hook
**Description:** Implement useKeyboardNav hook

---

#### Task 14.2: Add number key navigation (1-7 for tabs)
**Description:** Add number key navigation (1-7 for tabs)

---

#### Task 14.3: Add vim movement keys (j/k/h/l)
**Description:** Add vim movement keys (j/k/h/l)

---

#### Task 14.4: Add action shortcuts (y/n for confirm/reject)
**Description:** Add action shortcuts (y/n for confirm/reject)

---

#### Task 14.5: Implement help overlay (?key)
**Description:** Implement help overlay (?key)

---

#### Task 14.6: Implement command mode (:commands)
**Description:** Implement command mode (:commands)

---

## Deliverable 15: Integration & Testing

### Progress Tracker - Deliverable 15
| Task | Status | Verified |
|------|--------|----------|
| 15.1 Write unit tests for state machine | [ ] | [ ] |
| 15.2 Write unit tests for confirmation flow | [ ] | [ ] |
| 15.3 Write unit tests for memory system | [ ] | [ ] |
| 15.4 Write unit tests for evolution guardrails | [ ] | [ ] |
| 15.5 Write integration tests for E*Trade sandbox | [ ] | [ ] |
| 15.6 Write integration tests for full trade lifecycle | [ ] | [ ] |
| 15.7 Write E2E tests for UI flows | [ ] | [ ] |
| 15.8 End-to-end manual verification | [ ] | [ ] |
| 15.9 Documentation and README | [ ] | [ ] |

---

#### Task 15.1: Write unit tests for state machine
**Description:** Write unit tests for state machine

---

#### Task 15.2: Write unit tests for confirmation flow
**Description:** Write unit tests for confirmation flow

---

#### Task 15.3: Write unit tests for memory system
**Description:** Write unit tests for memory system

---

#### Task 15.4: Write unit tests for evolution guardrails
**Description:** Write unit tests for evolution guardrails

---

#### Task 15.5: Write integration tests for E*Trade sandbox
**Description:** Write integration tests for E*Trade sandbox

---

#### Task 15.6: Write integration tests for full trade lifecycle
**Description:** Write integration tests for full trade lifecycle

---

#### Task 15.7: Write E2E tests for UI flows
**Description:** Write E2E tests for UI flows

---

#### Task 15.8: End-to-end manual verification
**Description:** End-to-end manual verification

---

#### Task 15.9: Documentation and README
**Description:** Documentation and README

---

