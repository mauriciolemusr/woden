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
| 2.1 Implement OAuth 1.0a flow in `backend/broker/oauth.py` | [x] | [x] |
| 2.2 Implement secure token store in `backend/broker/token_store.... | [x] | [x] |
| 2.3 Implement E*Trade client wrapper in `backend/broker/client.p... | [x] | [x] |
| 2.4 Implement account operations in `backend/broker/accounts.py` | [x] | [x] |
| 2.5 Implement order operations in `backend/broker/orders.py` | [x] | [x] |
| 2.6 Implement auth router API endpoints in `backend/api/auth_rou... | [x] | [x] |
| 2.7 Write integration tests for E*Trade sandbox | [x] | [x] |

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
| 4.1 Implement order state machine in `backend/trading/state_mach... | [x] | [x] |
| 4.2 Implement trade proposal generation in `backend/trading/prop... | [x] | [x] |
| 4.3 Implement confirmation flow in `backend/trading/confirmation... | [x] | [x] |
| 4.4 Implement order execution in `backend/trading/execution.py` | [x] | [x] |
| 4.5 Implement position manager with stop monitoring in `backend/... | [x] | [x] |
| 4.6 Implement fuzzy match for confirmations in `backend/utils/fu... | [x] | [x] |
| 4.7 Implement proposal deduplication in `backend/utils/deduplica... | [x] | [x] |
| 4.8 Implement trade router API endpoints in `backend/api/trade_r... | [x] | [x] |
| 4.9 Implement position router API endpoints in `backend/api/posi... | [x] | [x] |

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
| 7.1 Implement memory manager in `backend/memory/manager.py` | [x] | [x] |
| 7.2 Implement trade journal in `backend/memory/journal.py` | [x] | [x] |
| 7.3 Implement pattern recognition in `backend/memory/patterns.py... | [x] | [x] |
| 7.4 Implement mistake tracking in `backend/memory/mistakes.py` | [x] | [x] |
| 7.5 Implement audit hash chain in `backend/audit/hash_chain.py` | [x] | [x] |
| 7.6 Implement structured audit logger in `backend/audit/logger.p... | [x] | [x] |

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
| 8.1 Set up TypeScript project structure for gateway | [x] | [x] |
| 8.2 Implement WebSocket server in `gateway/src/server.ts` | [x] | [x] |
| 8.3 Implement WhatsApp client (Baileys) in `gateway/src/whatsapp... | [x] | [x] |
| 8.4 Implement WhatsApp QR auth in `gateway/src/whatsapp/qr.ts` | [x] | [x] |
| 8.5 Implement Discord bot in `gateway/src/discord/bot.ts` | [x] | [x] |
| 8.6 Implement Telegram bot in `gateway/src/telegram/bot.ts` | [x] | [x] |
| 8.7 Define message types in `gateway/src/types/messages.ts` | [x] | [x] |
| 8.8 Implement message routing in `backend/messaging/router.py` | [x] | [x] |
| 8.9 Implement session management in `backend/messaging/session.p... | [x] | [x] |
| 8.10 Implement message formatters in `backend/messaging/formatter... | [x] | [x] |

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
| 9.1 Implement cron scheduler in `backend/coordinator/scheduler.p... | [x] | [x] |
| 9.2 Implement opportunity triggers in `backend/coordinator/trigg... | [x] | [x] |
| 9.3 Implement crash recovery in `backend/coordinator/recovery.py... | [x] | [x] |
| 9.4 Implement error recovery system in `backend/coordinator/erro... | [x] | [x] |
| 9.5 Implement health check router in `backend/api/health_router.... | [x] | [x] |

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
| 11.1 Set up Next.js 14 project with TypeScript | [x] | [x] |
| 11.2 Configure terminal CSS theme (colors, fonts) in `frontend/sr... | [x] | [x] |
| 11.3 Implement TerminalFrame layout component | [x] | [x] |
| 11.4 Implement Header, Navigation, StatusBar components | [x] | [x] |
| 11.5 Implement shared terminal components (TerminalText, Terminal... | [x] | [x] |
| 11.6 Implement WebSocket client hook in `frontend/src/hooks/useWe... | [x] | [x] |
| 11.7 Define WebSocket message types in `frontend/src/types/websoc... | [x] | [x] |
| 11.8 Implement Zustand stores (portfolio, proposals, UI) | [x] | [x] |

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
| 13.7 Implement Configuration page | [x] | [x] |
| 13.8 Implement Logs page with real-time stream | [x] | [x] |
| 13.9 Implement log filtering and export | [x] | [x] |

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
| 15.1 Write unit tests for state machine | [x] | [x] |
| 15.2 Write unit tests for confirmation flow | [x] | [x] |
| 15.3 Write unit tests for memory system | [x] | [x] |
| 15.4 Write unit tests for evolution guardrails | [x] | [x] |
| 15.5 Write integration tests for E*Trade sandbox | [x] | [x] |
| 15.6 Write integration tests for full trade lifecycle | [x] | [x] |
| 15.7 Write E2E tests for UI flows | [x] | [x] |
| 15.8 End-to-end manual verification | [x] | [x] |
| 15.9 Documentation and README | [x] | [x] |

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


## Deliverable 16: PostgreSQL Infrastructure


### Progress Tracker - Deliverable 16
| Task | Status | Verified |
|------|--------|----------|
| 16.1 Add PostgreSQL service to docker-compose | [x] | [x] |
| 16.2 Add Python database dependencies to pypr | [x] | [x] |
| 16.3 Add database environment variables to .e | [x] | [x] |
| 16.4 Add database configuration section to ba | [x] | [x] |

---

### Task 16.1: Add PostgreSQL service to docker-compose.yml with postgres:16-alpine, environment variables, volumes, health check, and update backend service to depend on postgres
**Files:** `docker-compose.yml`

**Description:**
Add PostgreSQL service to docker-compose.yml with postgres:16-alpine, environment variables, volumes, health check, and update backend service to depend on postgres

**Test Case:**
```
docker-compose config validates, postgres service defined with healthcheck
```

---

### Task 16.2: Add Python database dependencies to pyproject.toml: sqlalchemy[asyncio]>=2.0, asyncpg>=0.29.0, alembic>=1.13.0
**Files:** `pyproject.toml`

**Description:**
Add Python database dependencies to pyproject.toml: sqlalchemy[asyncio]>=2.0, asyncpg>=0.29.0, alembic>=1.13.0

**Test Case:**
```
pip install -e . succeeds with new dependencies
```

---

### Task 16.3: Add database environment variables to .env.example: DATABASE_URL, DATABASE_POOL_SIZE, DATABASE_MAX_OVERFLOW
**Files:** `.env.example`

**Description:**
Add database environment variables to .env.example: DATABASE_URL, DATABASE_POOL_SIZE, DATABASE_MAX_OVERFLOW

**Test Case:**
```
.env.example contains all DATABASE_* variables with sensible defaults
```

---

### Task 16.4: Add database configuration section to backend/config.py with DatabaseConfig dataclass and loading from environment
**Files:** `backend/config.py`

**Description:**
Add database configuration section to backend/config.py with DatabaseConfig dataclass and loading from environment

**Test Case:**
```
ConfigManager.database returns DatabaseConfig with pool settings
```

---

## Deliverable 17: Database Connection & Base Models


### Progress Tracker - Deliverable 17
| Task | Status | Verified |
|------|--------|----------|
| 17.1 Create backend/db/__init__.py with expor | [x] | [x] |
| 17.2 Create backend/db/base.py with SQLAlchem | [x] | [x] |
| 17.3 Create backend/db/connection.py with asy | [x] | [x] |

---

### Task 17.1: Create backend/db/__init__.py with exports for Base, get_db, AsyncSession
**Files:** `backend/db/__init__.py`

**Description:**
Create backend/db/__init__.py with exports for Base, get_db, AsyncSession

**Test Case:**
```
from backend.db import Base, get_db imports successfully
```

---

### Task 17.2: Create backend/db/base.py with SQLAlchemy declarative Base, TimestampMixin (created_at, updated_at), and UUIDMixin
**Files:** `backend/db/base.py`

**Description:**
Create backend/db/base.py with SQLAlchemy declarative Base, TimestampMixin (created_at, updated_at), and UUIDMixin

**Test Case:**
```
Base class has metadata, mixins provide expected columns
```

---

### Task 17.3: Create backend/db/connection.py with async engine factory, session factory, connection pool config, and get_db dependency
**Files:** `backend/db/connection.py`

**Description:**
Create backend/db/connection.py with async engine factory, session factory, connection pool config, and get_db dependency

**Test Case:**
```
async with get_db() as session works, pool_size matches config
```

---

## Deliverable 18: SQLAlchemy ORM Models


### Progress Tracker - Deliverable 18
| Task | Status | Verified |
|------|--------|----------|
| 18.1 Create backend/db/models/__init__.py exp | [x] | [x] |
| 18.2 Create backend/db/models/trade.py with T | [x] | [x] |
| 18.3 Create backend/db/models/order.py with O | [x] | [x] |
| 18.4 Create backend/db/models/position.py wit | [x] | [x] |
| 18.5 Create backend/db/models/market.py with  | [x] | [x] |
| 18.6 Create backend/db/models/pattern.py with | [x] | [x] |
| 18.7 Create backend/db/models/persona.py with | [x] | [x] |
| 18.8 Create backend/db/models/log.py with Log | [x] | [x] |

---

### Task 18.1: Create backend/db/models/__init__.py exporting all models
**Files:** `backend/db/models/__init__.py`

**Description:**
Create backend/db/models/__init__.py exporting all models

**Test Case:**
```
All model classes importable from backend.db.models
```

---

### Task 18.2: Create backend/db/models/trade.py with TradeProposalModel and TradeEntryModel tables (UUID pk, symbol, side, quantity, rationale JSONB, status, fingerprint, FKs)
**Files:** `backend/db/models/trade.py`

**Description:**
Create backend/db/models/trade.py with TradeProposalModel and TradeEntryModel tables (UUID pk, symbol, side, quantity, rationale JSONB, status, fingerprint, FKs)

**Test Case:**
```
Models have correct columns, JSONB for rationale, proper FKs
```

---

### Task 18.3: Create backend/db/models/order.py with OrderModel and OrderFillModel tables (broker_order_id, status, filled_qty, commission)
**Files:** `backend/db/models/order.py`

**Description:**
Create backend/db/models/order.py with OrderModel and OrderFillModel tables (broker_order_id, status, filled_qty, commission)

**Test Case:**
```
OrderModel has FK to proposal, OrderFillModel has FK to order
```

---

### Task 18.4: Create backend/db/models/position.py with PositionModel and StopMonitorModel tables (symbol, quantity, entry_price, unrealized_pnl, stop targets)
**Files:** `backend/db/models/position.py`

**Description:**
Create backend/db/models/position.py with PositionModel and StopMonitorModel tables (symbol, quantity, entry_price, unrealized_pnl, stop targets)

**Test Case:**
```
StopMonitorModel has FK to position, take_profit fields exist
```

---

### Task 18.5: Create backend/db/models/market.py with WatchlistModel, WatchlistItemModel, QuoteModel tables (alert_prices JSONB, last_price, bid, ask, volume)
**Files:** `backend/db/models/market.py`

**Description:**
Create backend/db/models/market.py with WatchlistModel, WatchlistItemModel, QuoteModel tables (alert_prices JSONB, last_price, bid, ask, volume)

**Test Case:**
```
WatchlistItemModel has FK to watchlist, JSONB alert_prices
```

---

### Task 18.6: Create backend/db/models/pattern.py with PatternModel and MistakeModel tables (type, significance, confidence, category, severity, lesson_learned)
**Files:** `backend/db/models/pattern.py`

**Description:**
Create backend/db/models/pattern.py with PatternModel and MistakeModel tables (type, significance, confidence, category, severity, lesson_learned)

**Test Case:**
```
MistakeModel has optional FK to trade, enums for type/category
```

---

### Task 18.7: Create backend/db/models/persona.py with PersonaModel, TradingRuleModel, EvolutionEventModel tables (version, traits JSONB, trading_style JSONB, trait_changes JSONB)
**Files:** `backend/db/models/persona.py`

**Description:**
Create backend/db/models/persona.py with PersonaModel, TradingRuleModel, EvolutionEventModel tables (version, traits JSONB, trading_style JSONB, trait_changes JSONB)

**Test Case:**
```
JSONB columns serialize/deserialize correctly, FKs valid
```

---

### Task 18.8: Create backend/db/models/log.py with LogEntryModel table (level, category, message, timestamp, metadata JSONB) for persistent logs
**Files:** `backend/db/models/log.py`

**Description:**
Create backend/db/models/log.py with LogEntryModel table (level, category, message, timestamp, metadata JSONB) for persistent logs

**Test Case:**
```
LogEntryModel has index on timestamp and category
```

---

## Deliverable 19: Database Repositories


### Progress Tracker - Deliverable 19
| Task | Status | Verified |
|------|--------|----------|
| 19.1 Create backend/db/repositories/__init__. | [x] | [x] |
| 19.2 Create backend/db/repositories/base.py w | [x] | [x] |
| 19.3 Create backend/db/repositories/trade_rep | [x] | [x] |
| 19.4 Create backend/db/repositories/position_ | [x] | [x] |
| 19.5 Create backend/db/repositories/market_re | [x] | [x] |
| 19.6 Create backend/db/repositories/log_repo. | [x] | [x] |

---

### Task 19.1: Create backend/db/repositories/__init__.py exporting all repositories
**Files:** `backend/db/repositories/__init__.py`

**Description:**
Create backend/db/repositories/__init__.py exporting all repositories

**Test Case:**
```
All repository classes importable from backend.db.repositories
```

---

### Task 19.2: Create backend/db/repositories/base.py with BaseRepository providing generic CRUD (create, get_by_id, get_all, update, delete) using AsyncSession
**Files:** `backend/db/repositories/base.py`

**Description:**
Create backend/db/repositories/base.py with BaseRepository providing generic CRUD (create, get_by_id, get_all, update, delete) using AsyncSession

**Test Case:**
```
BaseRepository[T] works with any model, async methods function
```

---

### Task 19.3: Create backend/db/repositories/trade_repo.py with TradeRepository (get_recent, get_by_status, get_by_symbol, create_with_entry)
**Files:** `backend/db/repositories/trade_repo.py`

**Description:**
Create backend/db/repositories/trade_repo.py with TradeRepository (get_recent, get_by_status, get_by_symbol, create_with_entry)

**Test Case:**
```
get_recent(limit=50) returns trades ordered by created_at desc
```

---

### Task 19.4: Create backend/db/repositories/position_repo.py with PositionRepository (get_open, get_by_symbol, update_pnl, close_position)
**Files:** `backend/db/repositories/position_repo.py`

**Description:**
Create backend/db/repositories/position_repo.py with PositionRepository (get_open, get_by_symbol, update_pnl, close_position)

**Test Case:**
```
get_open() returns only status='open' positions
```

---

### Task 19.5: Create backend/db/repositories/market_repo.py with MarketRepository (upsert_quote, get_quotes, manage_watchlist)
**Files:** `backend/db/repositories/market_repo.py`

**Description:**
Create backend/db/repositories/market_repo.py with MarketRepository (upsert_quote, get_quotes, manage_watchlist)

**Test Case:**
```
upsert_quote updates existing or inserts new, returns Quote
```

---

### Task 19.6: Create backend/db/repositories/log_repo.py with LogRepository (create_entry, get_recent, get_by_category, get_by_level)
**Files:** `backend/db/repositories/log_repo.py`

**Description:**
Create backend/db/repositories/log_repo.py with LogRepository (create_entry, get_recent, get_by_category, get_by_level)

**Test Case:**
```
get_recent(limit=100) returns logs ordered by timestamp desc
```

---

## Deliverable 20: Alembic Migrations


### Progress Tracker - Deliverable 20
| Task | Status | Verified |
|------|--------|----------|
| 20.1 Create backend/migrations/alembic.ini wi | [x] | [x] |
| 20.2 Create backend/migrations/env.py with as | [x] | [x] |
| 20.3 Create backend/migrations/versions/001_i | [x] | [x] |

---

### Task 20.1: Create backend/migrations/alembic.ini with async driver config, script_location pointing to migrations/versions
**Files:** `backend/migrations/alembic.ini`

**Description:**
Create backend/migrations/alembic.ini with async driver config, script_location pointing to migrations/versions

**Test Case:**
```
alembic current runs without error
```

---

### Task 20.2: Create backend/migrations/env.py with async-compatible run_migrations_online using asyncpg, importing all models for autogenerate
**Files:** `backend/migrations/env.py`

**Description:**
Create backend/migrations/env.py with async-compatible run_migrations_online using asyncpg, importing all models for autogenerate

**Test Case:**
```
alembic revision --autogenerate detects models
```

---

### Task 20.3: Create backend/migrations/versions/001_initial_schema.py with all tables: trade_proposals, trade_entries, orders, order_fills, positions, stop_monitors, watchlists, watchlist_items, quotes, patterns, mistakes, personas, trading_rules, evolution_events, logs
**Files:** `backend/migrations/versions/001_initial_schema.py`

**Description:**
Create backend/migrations/versions/001_initial_schema.py with all tables: trade_proposals, trade_entries, orders, order_fills, positions, stop_monitors, watchlists, watchlist_items, quotes, patterns, mistakes, personas, trading_rules, evolution_events, logs

**Test Case:**
```
alembic upgrade head creates all 15 tables in postgres
```

---

## Deliverable 21: Backend Service Integration


### Progress Tracker - Deliverable 21
| Task | Status | Verified |
|------|--------|----------|
| 21.1 Update ProposalManager to use TradeRepos | [x] | [x] |
| 21.2 Update PositionManager to use PositionRe | [x] | [x] |
| 21.3 Update QuoteManager to use MarketReposit | [x] | [x] |
| 21.4 Create FastAPI dependency injection help | [x] | [x] |

---

### Task 21.1: Update ProposalManager to use TradeRepository instead of in-memory storage, inject repo via dependency injection
**Files:** `backend/trading/proposal.py`

**Description:**
Update ProposalManager to use TradeRepository instead of in-memory storage, inject repo via dependency injection

**Test Case:**
```
ProposalManager.create() persists to database, get_pending() queries DB
```

---

### Task 21.2: Update PositionManager to use PositionRepository, wire repo via FastAPI Depends
**Files:** `backend/trading/position_manager.py`

**Description:**
Update PositionManager to use PositionRepository, wire repo via FastAPI Depends

**Test Case:**
```
PositionManager.open_position() creates DB record, updates use repo
```

---

### Task 21.3: Update QuoteManager to use MarketRepository with write-through caching (TTLCache + DB persist)
**Files:** `backend/market/quotes.py`

**Description:**
Update QuoteManager to use MarketRepository with write-through caching (TTLCache + DB persist)

**Test Case:**
```
Quote fetch checks cache first, writes to DB on cache miss
```

---

### Task 21.4: Create FastAPI dependency injection helpers in backend/api/deps.py for get_trade_repo, get_position_repo, get_market_repo, get_log_repo
**Files:** `backend/api/deps.py`

**Description:**
Create FastAPI dependency injection helpers in backend/api/deps.py for get_trade_repo, get_position_repo, get_market_repo, get_log_repo

**Test Case:**
```
Depends(get_trade_repo) returns TradeRepository with active session
```

---

## Deliverable 22: WebSocket Initial State Handlers


### Progress Tracker - Deliverable 22
| Task | Status | Verified |
|------|--------|----------|
| 22.1 Update WebSocket handler to query databa | [x] | [x] |
| 22.2 Add initial state handler for 'positions | [x] | [x] |
| 22.3 Add initial state handler for 'trades' s | [x] | [x] |
| 22.4 Add initial state handler for 'proposals | [x] | [x] |
| 22.5 Add initial state handler for 'logs' sub | [x] | [x] |
| 22.6 Add initial state handler for 'strategy' | [x] | [x] |

---

### Task 22.1: Update WebSocket handler to query database and send initial state when client subscribes to 'portfolio' channel (open positions, totals)
**Files:** `backend/api/websocket.py`, `backend/main.py`

**Description:**
Update WebSocket handler to query database and send initial state when client subscribes to 'portfolio' channel (open positions, totals)

**Test Case:**
```
Subscribe to portfolio -> receive portfolio.update with positions array from DB
```

---

### Task 22.2: Add initial state handler for 'positions' subscription (query positions by status from DB)
**Files:** `backend/api/websocket.py`

**Description:**
Add initial state handler for 'positions' subscription (query positions by status from DB)

**Test Case:**
```
Subscribe to positions -> receive position.update batch from DB
```

---

### Task 22.3: Add initial state handler for 'trades' subscription (query recent 50 trade_entries from DB)
**Files:** `backend/api/websocket.py`

**Description:**
Add initial state handler for 'trades' subscription (query recent 50 trade_entries from DB)

**Test Case:**
```
Subscribe to trades -> receive trade.executed batch from DB
```

---

### Task 22.4: Add initial state handler for 'proposals' subscription (query pending proposals from DB)
**Files:** `backend/api/websocket.py`

**Description:**
Add initial state handler for 'proposals' subscription (query pending proposals from DB)

**Test Case:**
```
Subscribe to proposals -> receive proposal.created batch from DB
```

---

### Task 22.5: Add initial state handler for 'logs' subscription (query recent 100 logs from DB)
**Files:** `backend/api/websocket.py`

**Description:**
Add initial state handler for 'logs' subscription (query recent 100 logs from DB)

**Test Case:**
```
Subscribe to logs -> receive log.entry batch from DB
```

---

### Task 22.6: Add initial state handler for 'strategy' subscription (query current persona + rules from DB)
**Files:** `backend/api/websocket.py`

**Description:**
Add initial state handler for 'strategy' subscription (query current persona + rules from DB)

**Test Case:**
```
Subscribe to strategy -> receive strategy.update and persona.evolution from DB
```

---

## Deliverable 23: Data Sync Service


### Progress Tracker - Deliverable 23
| Task | Status | Verified |
|------|--------|----------|
| 23.1 Create backend/data_sync/__init__.py and | [x] | [x] |
| 23.2 Create backend/data_sync/syncers/quotes. | [x] | [x] |
| 23.3 Create backend/data_sync/syncers/account | [x] | [x] |
| 23.4 Create backend/data_sync/syncers/positio | [x] | [x] |
| 23.5 Create backend/data_sync/syncers/orders. | [x] | [x] |

---

### Task 23.1: Create backend/data_sync/__init__.py and backend/data_sync/service.py with DataSyncService orchestrator class
**Files:** `backend/data_sync/__init__.py`, `backend/data_sync/service.py`

**Description:**
Create backend/data_sync/__init__.py and backend/data_sync/service.py with DataSyncService orchestrator class

**Test Case:**
```
DataSyncService.start() initializes all syncers, stop() cleanly shuts down
```

---

### Task 23.2: Create backend/data_sync/syncers/quotes.py with QuoteSyncer - enhance existing TTLCache with DB write-through on cache miss
**Files:** `backend/data_sync/syncers/quotes.py`

**Description:**
Create backend/data_sync/syncers/quotes.py with QuoteSyncer - enhance existing TTLCache with DB write-through on cache miss

**Test Case:**
```
QuoteSyncer fetches from broker, caches 30s, writes to DB
```

---

### Task 23.3: Create backend/data_sync/syncers/accounts.py with AccountSyncer - 5min cache for balances, refresh on demand
**Files:** `backend/data_sync/syncers/accounts.py`

**Description:**
Create backend/data_sync/syncers/accounts.py with AccountSyncer - 5min cache for balances, refresh on demand

**Test Case:**
```
AccountSyncer.get_balance() returns cached value within 5min
```

---

### Task 23.4: Create backend/data_sync/syncers/positions.py with PositionSyncer - 2min cache, refresh on order events
**Files:** `backend/data_sync/syncers/positions.py`

**Description:**
Create backend/data_sync/syncers/positions.py with PositionSyncer - 2min cache, refresh on order events

**Test Case:**
```
PositionSyncer refreshes cache when order fills, persists to DB
```

---

### Task 23.5: Create backend/data_sync/syncers/orders.py with OrderSyncer - poll order status, update DB on changes
**Files:** `backend/data_sync/syncers/orders.py`

**Description:**
Create backend/data_sync/syncers/orders.py with OrderSyncer - poll order status, update DB on changes

**Test Case:**
```
OrderSyncer detects filled order, updates DB, broadcasts via WebSocket
```

---

## Deliverable 24: New API Endpoints


### Progress Tracker - Deliverable 24
| Task | Status | Verified |
|------|--------|----------|
| 24.1 Create backend/api/config_router.py with | [x] | [x] |
| 24.2 Create backend/api/persona_router.py wit | [x] | [x] |
| 24.3 Add CRUD endpoints to persona_router: GE | [x] | [x] |
| 24.4 Create backend/api/log_router.py with GE | [x] | [x] |
| 24.5 Add POST /api/sync/trigger endpoint to c | [x] | [x] |
| 24.6 Update health_router to add database con | [x] | [x] |
| 24.7 Update existing /api/trades/proposals en | [x] | [x] |
| 24.8 Update existing /api/positions endpoint  | [x] | [x] |

---

### Task 24.1: Create backend/api/config_router.py with GET /api/config endpoint returning system configuration for frontend config page
**Files:** `backend/api/config_router.py`

**Description:**
Create backend/api/config_router.py with GET /api/config endpoint returning system configuration for frontend config page

**Test Case:**
```
GET /api/config returns JSON with trading settings, broker status
```

---

### Task 24.2: Create backend/api/persona_router.py with GET /api/persona returning current persona data for strategy page
**Files:** `backend/api/persona_router.py`

**Description:**
Create backend/api/persona_router.py with GET /api/persona returning current persona data for strategy page

**Test Case:**
```
GET /api/persona returns persona with traits, trading_style from DB
```

---

### Task 24.3: Add CRUD endpoints to persona_router: GET/POST/PUT/DELETE /api/persona/rules for trading rules management
**Files:** `backend/api/persona_router.py`

**Description:**
Add CRUD endpoints to persona_router: GET/POST/PUT/DELETE /api/persona/rules for trading rules management

**Test Case:**
```
POST /api/persona/rules creates rule in DB, DELETE removes it
```

---

### Task 24.4: Create backend/api/log_router.py with GET /api/logs endpoint supporting filtering by level, category, time range
**Files:** `backend/api/log_router.py`

**Description:**
Create backend/api/log_router.py with GET /api/logs endpoint supporting filtering by level, category, time range

**Test Case:**
```
GET /api/logs?level=ERROR&limit=50 returns filtered logs from DB
```

---

### Task 24.5: Add POST /api/sync/trigger endpoint to config_router for manual sync trigger
**Files:** `backend/api/config_router.py`

**Description:**
Add POST /api/sync/trigger endpoint to config_router for manual sync trigger

**Test Case:**
```
POST /api/sync/trigger initiates DataSyncService refresh
```

---

### Task 24.6: Update health_router to add database connectivity check: 'database': 'connected' in health response
**Files:** `backend/api/health_router.py`

**Description:**
Update health_router to add database connectivity check: 'database': 'connected' in health response

**Test Case:**
```
GET /api/health returns {database: 'connected'} when DB reachable
```

---

### Task 24.7: Update existing /api/trades/proposals endpoint to use TradeRepository instead of in-memory
**Files:** `backend/api/trade_router.py`

**Description:**
Update existing /api/trades/proposals endpoint to use TradeRepository instead of in-memory

**Test Case:**
```
GET /api/trades/proposals returns proposals from database
```

---

### Task 24.8: Update existing /api/positions endpoint to use PositionRepository instead of in-memory
**Files:** `backend/api/position_router.py`

**Description:**
Update existing /api/positions endpoint to use PositionRepository instead of in-memory

**Test Case:**
```
GET /api/positions returns positions from database
```

---

## Deliverable 25: Remove Frontend Mock Data


### Progress Tracker - Deliverable 25
| Task | Status | Verified |
|------|--------|----------|
| 25.1 Remove MOCK_TRADES constant and mock use | [x] | [x] |
| 25.2 Remove MOCK_SECTIONS and MOCK_SETTINGS c | [x] | [x] |
| 25.3 Remove MOCK_RULES, MOCK_STRATEGIES, MOCK | [x] | [x] |
| 25.4 Remove generateMockLogs() function and m | [x] | [x] |

---

### Task 25.1: Remove MOCK_TRADES constant and mock useEffect initialization from frontend/src/app/history/page.tsx (lines ~17-95), keep WebSocket subscriptions
**Files:** `frontend/src/app/history/page.tsx`

**Description:**
Remove MOCK_TRADES constant and mock useEffect initialization from frontend/src/app/history/page.tsx (lines ~17-95), keep WebSocket subscriptions

**Test Case:**
```
History page loads without mock data, shows empty state or real WS data
```

---

### Task 25.2: Remove MOCK_SECTIONS and MOCK_SETTINGS constants from frontend/src/app/config/page.tsx (lines ~14-231), keep WebSocket integration
**Files:** `frontend/src/app/config/page.tsx`

**Description:**
Remove MOCK_SECTIONS and MOCK_SETTINGS constants from frontend/src/app/config/page.tsx (lines ~14-231), keep WebSocket integration

**Test Case:**
```
Config page loads settings from WebSocket/API, not hardcoded mocks
```

---

### Task 25.3: Remove MOCK_RULES, MOCK_STRATEGIES, MOCK_EVOLUTION_EVENTS, MOCK_PERSONA from frontend/src/app/strategy/page.tsx (lines ~18-123)
**Files:** `frontend/src/app/strategy/page.tsx`

**Description:**
Remove MOCK_RULES, MOCK_STRATEGIES, MOCK_EVOLUTION_EVENTS, MOCK_PERSONA from frontend/src/app/strategy/page.tsx (lines ~18-123)

**Test Case:**
```
Strategy page shows persona from WebSocket initial state, not mocks
```

---

### Task 25.4: Remove generateMockLogs() function and mock setInterval from frontend/src/app/logs/page.tsx (lines ~16-56)
**Files:** `frontend/src/app/logs/page.tsx`

**Description:**
Remove generateMockLogs() function and mock setInterval from frontend/src/app/logs/page.tsx (lines ~16-56)

**Test Case:**
```
Logs page shows real logs from WebSocket subscription, not generated mocks
```

---

## Deliverable 26: Backend Cleanup & Integration


### Progress Tracker - Deliverable 26
| Task | Status | Verified |
|------|--------|----------|
| 26.1 Remove mock fallback logic from backend/ | [x] | [x] |
| 26.2 Update backend/main.py lifespan to initi | [x] | [x] |
| 26.3 Wire DataSyncService into FastAPI lifesp | [x] | [x] |
| 26.4 Ensure all managers broadcast to WebSock | [x] | [x] |

---

### Task 26.1: Remove mock fallback logic from backend/market/quotes.py if any exists, rely on cache + real E*Trade API
**Files:** `backend/market/quotes.py`

**Description:**
Remove mock fallback logic from backend/market/quotes.py if any exists, rely on cache + real E*Trade API

**Test Case:**
```
QuoteManager raises error on API failure instead of returning mock data
```

---

### Task 26.2: Update backend/main.py lifespan to initialize database connection pool on startup and close on shutdown
**Files:** `backend/main.py`

**Description:**
Update backend/main.py lifespan to initialize database connection pool on startup and close on shutdown

**Test Case:**
```
Backend startup logs 'Database connected', shutdown logs 'Database disconnected'
```

---

### Task 26.3: Wire DataSyncService into FastAPI lifespan startup/shutdown sequence
**Files:** `backend/main.py`

**Description:**
Wire DataSyncService into FastAPI lifespan startup/shutdown sequence

**Test Case:**
```
DataSyncService.start() called after DB init, stop() called before DB close
```

---

### Task 26.4: Ensure all managers broadcast to WebSocket after DB writes (trade.executed, position.update, etc.)
**Files:** `backend/trading/execution.py`, `backend/trading/position_manager.py`

**Description:**
Ensure all managers broadcast to WebSocket after DB writes (trade.executed, position.update, etc.)

**Test Case:**
```
Creating trade in DB triggers WebSocket broadcast to subscribed clients
```

---

## Deliverable 27: Verification & Testing


### Progress Tracker - Deliverable 27
| Task | Status | Verified |
|------|--------|----------|
| 27.1 Verify PostgreSQL container starts and a | [x] | [x] |
| 27.2 Run Alembic migrations and verify all 15 | [x] | [x] |
| 27.3 Verify health endpoint includes database | [x] | [x] |
| 27.4 Test WebSocket initial state: connect to | [x] | [x] |
| 27.5 Test E*Trade quote flow with DB persiste | [x] | [x] |
| 27.6 Run full test suite: WODEN_ENV=test pyte | [x] | [x] |
| 27.7 Verify frontend pages load without mock  | [x] | [x] |

---

### Task 27.1: Verify PostgreSQL container starts and accepts connections: docker-compose up -d postgres && docker exec woden-postgres pg_isready

**Description:**
Verify PostgreSQL container starts and accepts connections: docker-compose up -d postgres && docker exec woden-postgres pg_isready

**Test Case:**
```
pg_isready returns success, psql can connect
```

---

### Task 27.2: Run Alembic migrations and verify all 15 tables created: alembic upgrade head && psql -c '\dt'

**Description:**
Run Alembic migrations and verify all 15 tables created: alembic upgrade head && psql -c '\dt'

**Test Case:**
```
\dt shows all tables: trade_proposals, orders, positions, logs, etc.
```

---

### Task 27.3: Verify health endpoint includes database status: curl /api/health shows database: connected

**Description:**
Verify health endpoint includes database status: curl /api/health shows database: connected

**Test Case:**
```
Health response JSON includes {database: 'connected'}
```

---

### Task 27.4: Test WebSocket initial state: connect to ws://localhost:8765/ws, subscribe to trades, verify DB query response

**Description:**
Test WebSocket initial state: connect to ws://localhost:8765/ws, subscribe to trades, verify DB query response

**Test Case:**
```
Subscription returns empty array or real trades from DB, not mock data
```

---

### Task 27.5: Test E*Trade quote flow with DB persistence: GET /api/market/quotes?symbols=AAPL, then SELECT * FROM quotes

**Description:**
Test E*Trade quote flow with DB persistence: GET /api/market/quotes?symbols=AAPL, then SELECT * FROM quotes

**Test Case:**
```
Quote appears in quotes table with correct symbol, price, timestamp
```

---

### Task 27.6: Run full test suite: WODEN_ENV=test pytest tests/ -v

**Description:**
Run full test suite: WODEN_ENV=test pytest tests/ -v

**Test Case:**
```
All existing tests pass, no regressions from DB integration
```

---

### Task 27.7: Verify frontend pages load without mock data: /history, /logs, /strategy, /config show empty or real data

**Description:**
Verify frontend pages load without mock data: /history, /logs, /strategy, /config show empty or real data

**Test Case:**
```
No hardcoded mock data visible, pages respond to WebSocket events
```

---

## Deliverable 28: Settings Configuration UI


### Progress Tracker - Deliverable 28
| Task | Status | Verified |
|------|--------|----------|
| 28.1 Define settings schema in ConfigStore | [x] | [x] |
| 28.2 Create Trading Settings section | [x] | [x] |
| 28.3 Create API Keys section | [x] | [x] |
| 28.4 Create Database section | [x] | [x] |
| 28.5 Create Messaging section | [x] | [x] |
| 28.6 Create Server section | [x] | [x] |
| 28.7 Wire save functionality to backend | [x] | [x] |
| 28.8 Add config validation and dirty state | [x] | [x] |

---

### Task 28.1: Define settings schema in ConfigStore - Add typed settings arrays for each section (trading, api, database, messaging, server) with proper TypeScript interfaces
**Files:** `frontend/src/stores/configStore.ts`

**Description:**
Define settings schema in ConfigStore - Add typed settings arrays for each section (trading, api, database, messaging, server) with proper TypeScript interfaces

**Test Case:**
```
ConfigStore exports typed sections/settings arrays
```

---

### Task 28.2: Create Trading Settings section - Add trading mode selector (supervised/paper/live), max position size input, max daily loss limit
**Files:** `frontend/src/app/config/page.tsx`, `frontend/src/stores/configStore.ts`

**Description:**
Create Trading Settings section - Add trading mode selector (supervised/paper/live), max position size input, max daily loss limit

**Test Case:**
```
Trading section renders with dropdown and numeric inputs
```

---

### Task 28.3: Create API Keys section - Add Anthropic API key input (masked), Claude model selector
**Files:** `frontend/src/app/config/page.tsx`, `frontend/src/stores/configStore.ts`

**Description:**
Create API Keys section - Add Anthropic API key input (masked), Claude model selector

**Test Case:**
```
API section shows masked key input and model dropdown
```

---

### Task 28.4: Create Database section - Add read-only connection URL display (masked), pool settings
**Files:** `frontend/src/app/config/page.tsx`, `frontend/src/stores/configStore.ts`

**Description:**
Create Database section - Add read-only connection URL display (masked), pool settings

**Test Case:**
```
Database section shows masked URL
```

---

### Task 28.5: Create Messaging section - Add enable toggles for Discord/Telegram/WhatsApp
**Files:** `frontend/src/app/config/page.tsx`, `frontend/src/stores/configStore.ts`

**Description:**
Create Messaging section - Add enable toggles for Discord/Telegram/WhatsApp

**Test Case:**
```
Each platform has toggle switch
```

---

### Task 28.6: Create Server section - Add read-only port displays
**Files:** `frontend/src/app/config/page.tsx`, `frontend/src/stores/configStore.ts`

**Description:**
Create Server section - Add read-only port displays

**Test Case:**
```
Server section shows ports
```

---

### Task 28.7: Wire save functionality to backend /api/config endpoints
**Files:** `frontend/src/stores/configStore.ts`

**Description:**
Wire save functionality to backend /api/config endpoints

**Test Case:**
```
Save button calls API
```

---

### Task 28.8: Add config validation and dirty state tracking
**Files:** `frontend/src/stores/configStore.ts`

**Description:**
Add config validation and dirty state tracking

**Test Case:**
```
Invalid inputs show errors, unsaved indicator works
```

---

## Deliverable 29: ETrade OAuth Authentication UI


### Progress Tracker - Deliverable 29
| Task | Status | Verified |
|------|--------|----------|
| 29.1 Add OAuth connection status component | [x] | [x] |
| 29.2 Implement Connect ETrade button | [x] | [x] |
| 29.3 Display authorize URL and verifier input | [x] | [x] |
| 29.4 Implement Complete Authentication | [x] | [x] |
| 29.5 Add token refresh with expiry display | [x] | [x] |
| 29.6 Implement Disconnect functionality | [x] | [x] |

---

### Task 29.1: Add OAuth connection status component showing current auth state
**Files:** `frontend/src/components/config/ETradeAuthSection.tsx`

**Description:**
Add OAuth connection status component showing current auth state

**Test Case:**
```
Shows connected/disconnected status
```

---

### Task 29.2: Implement Connect ETrade button calling /api/auth/start
**Files:** `frontend/src/components/config/ETradeAuthSection.tsx`

**Description:**
Implement Connect ETrade button calling /api/auth/start

**Test Case:**
```
Button starts OAuth flow
```

---

### Task 29.3: Display authorize URL and verifier code input after OAuth start
**Files:** `frontend/src/components/config/ETradeAuthSection.tsx`

**Description:**
Display authorize URL and verifier code input after OAuth start

**Test Case:**
```
URL displayed, input accepts verifier
```

---

### Task 29.4: Implement Complete Authentication calling /api/auth/complete
**Files:** `frontend/src/components/config/ETradeAuthSection.tsx`

**Description:**
Implement Complete Authentication calling /api/auth/complete

**Test Case:**
```
Verifier submitted, tokens received
```

---

### Task 29.5: Add token refresh with expiry display
**Files:** `frontend/src/components/config/ETradeAuthSection.tsx`

**Description:**
Add token refresh with expiry display

**Test Case:**
```
Shows expiry time, refresh button works
```

---

### Task 29.6: Implement Disconnect calling /api/auth/revoke
**Files:** `frontend/src/components/config/ETradeAuthSection.tsx`

**Description:**
Implement Disconnect calling /api/auth/revoke

**Test Case:**
```
Disconnect clears tokens
```

---

## Deliverable 30: WhatsApp QR Connection UI


### Progress Tracker - Deliverable 30
| Task | Status | Verified |
|------|--------|----------|
| 30.1 Investigate WhatsApp gateway QR implementation | [x] | [x] |
| 30.2 Create WhatsApp API proxy endpoints | [x] | [x] |
| 30.3 Add WhatsApp Connection section component | [x] | [x] |
| 30.4 Implement QR code display with auto-refresh | [x] | [x] |
| 30.5 Show connection status via WebSocket | [x] | [x] |
| 30.6 Disconnect/reconnect functionality | [x] | [x] |

---

### Task 30.1: Investigate WhatsApp gateway QR implementation - find endpoints
**Files:** `gateway/*`, `backend/messaging/*`

**Description:**
Investigate WhatsApp gateway QR implementation - find endpoints

**Test Case:**
```
Document findings in code comments
```

---

### Task 30.2: Create WhatsApp API proxy endpoints in backend
**Files:** `backend/api/whatsapp_router.py`

**Description:**
Create WhatsApp API proxy endpoints in backend

**Test Case:**
```
Endpoints proxy to gateway
```

---

### Task 30.3: Add WhatsApp Connection section component
**Files:** `frontend/src/components/config/WhatsAppSection.tsx`

**Description:**
Add WhatsApp Connection section component

**Test Case:**
```
Section renders in config
```

---

### Task 30.4: Implement QR code display with auto-refresh
**Files:** `frontend/src/components/config/WhatsAppSection.tsx`

**Description:**
Implement QR code display with auto-refresh

**Test Case:**
```
QR renders, refreshes on expiry
```

---

### Task 30.5: Show connection status and linked phone via WebSocket
**Files:** `frontend/src/components/config/WhatsAppSection.tsx`

**Description:**
Show connection status and linked phone via WebSocket

**Test Case:**
```
Status updates in real-time
```

---

### Task 30.6: Disconnect/reconnect functionality
**Files:** `frontend/src/components/config/WhatsAppSection.tsx`

**Description:**
Disconnect/reconnect functionality

**Test Case:**
```
Can disconnect and re-authenticate
```

---

## Deliverable 31: End-to-End Trade Flow Test UI


### Progress Tracker - Deliverable 31
| Task | Status | Verified |
|------|--------|----------|
| 31.1 Add System Test section/tab to config page | [x] | [x] |
| 31.2 Create ConnectionTestPanel for health checks | [x] | [x] |
| 31.3 Create TradeFlowTestPanel for full trade cycle | [x] | [x] |
| 31.4 Add TestResultsDisplay with pass/fail badges | [x] | [x] |
| 31.5 Add TestLogViewer for scrollable logs | [x] | [x] |

---

### Task 31.1: Add System Test section/tab to config page
**Files:** `frontend/src/app/config/page.tsx`

**Description:**
Add System Test section/tab to config page

**Test Case:**
```
Test section visible in config
```

---

### Task 31.2: Create ConnectionTestPanel for health checks
**Files:** `frontend/src/components/config/ConnectionTestPanel.tsx`

**Description:**
Create ConnectionTestPanel for health checks

**Test Case:**
```
Tests database, broker, WebSocket
```

---

### Task 31.3: Create TradeFlowTestPanel for full trade cycle
**Files:** `frontend/src/components/config/TradeFlowTestPanel.tsx`

**Description:**
Create TradeFlowTestPanel for full trade cycle

**Test Case:**
```
Creates proposal, confirms, executes
```

---

### Task 31.4: Add TestResultsDisplay with pass/fail badges
**Files:** `frontend/src/components/config/TestResultsDisplay.tsx`

**Description:**
Add TestResultsDisplay with pass/fail badges

**Test Case:**
```
Shows results with timing
```

---

### Task 31.5: Add TestLogViewer for scrollable logs
**Files:** `frontend/src/components/config/TestLogViewer.tsx`

**Description:**
Add TestLogViewer for scrollable logs

**Test Case:**
```
Logs display with auto-scroll
```

---
