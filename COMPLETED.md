# Woden Trading Assistant - Completed Deliverables

> All implementation work is complete. This document archives the 31 deliverables that built Woden from scratch.

---

## Summary

| Phase | Deliverables | Tasks | Status |
|-------|--------------|-------|--------|
| **Foundation** | 1-4 | 30 | Complete |
| **AI & Evolution** | 5-7 | 19 | Complete |
| **Messaging & Coordination** | 8-10 | 19 | Complete |
| **Terminal UI** | 11-14 | 33 | Complete |
| **Testing & Database** | 15-20 | 44 | Complete |
| **Integration** | 21-27 | 42 | Complete |
| **Settings UI** | 28-31 | 25 | Complete |
| **Total** | **31** | **212** | **Complete** |

---

## Phase 1: Foundation (Deliverables 1-4)

### Deliverable 1: Foundation Layer
**Completed:** 2026-01-28

| Task | Description |
|------|-------------|
| 1.1 | Create project structure and pyproject.toml |
| 1.2 | Implement all enums (OrderStatus, TradingMode, ErrorCategory) |
| 1.3 | Implement ConfigManager singleton |
| 1.4 | Implement TradeProposal, TradeEntry models |
| 1.5 | Implement Order, OrderFill models |
| 1.6 | Implement Position, StopMonitor models |
| 1.7 | Implement Quote, Watchlist models |
| 1.8 | Implement error types and catalog |

**Files:** `backend/models/`, `backend/config.py`, `pyproject.toml`

---

### Deliverable 2: E*Trade Broker Integration
**Completed:** 2026-01-28

| Task | Description |
|------|-------------|
| 2.1 | Implement OAuth 1.0a flow |
| 2.2 | Implement secure token store (encryption, keyring) |
| 2.3 | Implement E*Trade client wrapper (rate limiting) |
| 2.4 | Implement account operations |
| 2.5 | Implement order operations (preview, place, status) |
| 2.6 | Implement auth router API endpoints |
| 2.7 | Write integration tests for E*Trade sandbox |

**Files:** `backend/broker/`, `backend/api/auth_router.py`

---

### Deliverable 3: Market Data System
**Completed:** 2026-01-28

| Task | Description |
|------|-------------|
| 3.1 | Implement quote provider with caching |
| 3.2 | Implement watchlist management |
| 3.3 | Implement technical indicators (RSI, MACD, SMA) |
| 3.4 | Implement market calendar (holidays, hours) |
| 3.5 | Implement opportunity scanner |
| 3.6 | Implement market router API endpoints |

**Files:** `backend/market/`, `backend/api/market_router.py`

---

### Deliverable 4: Trading Engine
**Completed:** 2026-01-28

| Task | Description |
|------|-------------|
| 4.1 | Implement order state machine |
| 4.2 | Implement trade proposal generation |
| 4.3 | Implement confirmation flow |
| 4.4 | Implement order execution |
| 4.5 | Implement position manager with stop monitoring |
| 4.6 | Implement fuzzy match for confirmations |
| 4.7 | Implement proposal deduplication |
| 4.8 | Implement trade router API endpoints |
| 4.9 | Implement position router API endpoints |

**Files:** `backend/trading/`, `backend/utils/`, `backend/api/trade_router.py`, `backend/api/position_router.py`

---

## Phase 2: AI & Evolution (Deliverables 5-7)

### Deliverable 5: Claude AI Integration
**Completed:** 2026-01-29

| Task | Description |
|------|-------------|
| 5.1 | Implement Claude API client with retry |
| 5.2 | Implement system prompt builder |
| 5.3 | Implement market analyst prompts |
| 5.4 | Implement response extractor |
| 5.5 | Create initial system prompt template |

**Files:** `backend/ai/`, `config/prompts/`

---

### Deliverable 6: Persona & Evolution System
**Completed:** 2026-01-29

| Task | Description |
|------|-------------|
| 6.1 | Define persona traits schema |
| 6.2 | Implement persona manager |
| 6.3 | Implement persona snapshotting |
| 6.4 | Implement confidence scoring |
| 6.5 | Implement rule management |
| 6.6 | Implement reflection prompts |
| 6.7 | Implement evolution guardrails |
| 6.8 | Implement evolution engine |

**Files:** `backend/persona/`, `backend/evolution/`, `config/persona.yaml`, `config/guardrails.yaml`

---

### Deliverable 7: Memory System
**Completed:** 2026-01-29

| Task | Description |
|------|-------------|
| 7.1 | Implement memory manager |
| 7.2 | Implement trade journal |
| 7.3 | Implement pattern recognition |
| 7.4 | Implement mistake tracking |
| 7.5 | Implement audit hash chain |
| 7.6 | Implement structured audit logger |

**Files:** `backend/memory/`, `backend/audit/`, `.woden-memory/`

---

## Phase 3: Messaging & Coordination (Deliverables 8-10)

### Deliverable 8: Messaging Gateway
**Completed:** 2026-01-29

| Task | Description |
|------|-------------|
| 8.1 | Set up TypeScript project structure |
| 8.2 | Implement WebSocket server |
| 8.3 | Implement WhatsApp client (Baileys) |
| 8.4 | Implement WhatsApp QR auth |
| 8.5 | Implement Discord bot |
| 8.6 | Implement Telegram bot |
| 8.7 | Define message types |
| 8.8 | Implement message routing |
| 8.9 | Implement session management |
| 8.10 | Implement message formatters |

**Files:** `gateway/`, `backend/messaging/`

---

### Deliverable 9: Coordinator & Scheduler
**Completed:** 2026-01-29

| Task | Description |
|------|-------------|
| 9.1 | Implement cron scheduler |
| 9.2 | Implement opportunity triggers |
| 9.3 | Implement crash recovery |
| 9.4 | Implement error recovery system |
| 9.5 | Implement health check router |

**Files:** `backend/coordinator/`, `backend/api/health_router.py`

---

### Deliverable 10: FastAPI Application
**Completed:** 2026-01-29

| Task | Description |
|------|-------------|
| 10.1 | Implement FastAPI lifespan |
| 10.2 | Wire all routers and dependencies |
| 10.3 | Implement WebSocket endpoint for UI |
| 10.4 | Create docker-compose.yml |

**Files:** `backend/main.py`, `docker-compose.yml`

---

## Phase 4: Terminal UI (Deliverables 11-14)

### Deliverable 11: Terminal UI Foundation
**Completed:** 2026-01-30

| Task | Description |
|------|-------------|
| 11.1 | Set up Next.js 14 project with TypeScript |
| 11.2 | Configure terminal CSS theme (colors, fonts) |
| 11.3 | Implement TerminalFrame layout component |
| 11.4 | Implement Header, Navigation, StatusBar |
| 11.5 | Implement shared terminal components |
| 11.6 | Implement WebSocket client hook |
| 11.7 | Define WebSocket message types |
| 11.8 | Implement Zustand stores |

**Files:** `frontend/src/app/`, `frontend/src/components/layout/`, `frontend/src/hooks/`, `frontend/src/stores/`, `frontend/src/styles/`

---

### Deliverable 12: Terminal UI Core Views
**Completed:** 2026-01-30

| Task | Description |
|------|-------------|
| 12.1 | Implement Dashboard page with PortfolioSummary |
| 12.2 | Implement ActiveProposals widget |
| 12.3 | Implement RecentTrades ticker |
| 12.4 | Implement SystemStatus indicators |
| 12.5 | Implement P&L sparkline chart (ASCII) |
| 12.6 | Implement Positions page with PositionsTable |
| 12.7 | Implement Position signals/alerts panel |
| 12.8 | Implement Trade History page with filtering |
| 12.9 | Implement History statistics panel |
| 12.10 | Implement cumulative P&L chart |

**Files:** `frontend/src/app/`, `frontend/src/components/dashboard/`, `frontend/src/components/positions/`, `frontend/src/components/history/`

---

### Deliverable 13: Terminal UI Interactive Features
**Completed:** 2026-01-30

| Task | Description |
|------|-------------|
| 13.1 | Implement Proposals page with ProposalCard list |
| 13.2 | Implement ProposalDetail with reasoning display |
| 13.3 | Implement Confirm/Reject actions with countdown |
| 13.4 | Implement Strategy page with rules editor |
| 13.5 | Implement confidence score bars |
| 13.6 | Implement evolution timeline |
| 13.7 | Implement Configuration page |
| 13.8 | Implement Logs page with real-time stream |
| 13.9 | Implement log filtering and export |

**Files:** `frontend/src/app/proposals/`, `frontend/src/app/strategy/`, `frontend/src/app/config/`, `frontend/src/app/logs/`

---

### Deliverable 14: Terminal UI Keyboard Navigation
**Completed:** 2026-01-30

| Task | Description |
|------|-------------|
| 14.1 | Implement useKeyboardNav hook |
| 14.2 | Add number key navigation (1-7 for tabs) |
| 14.3 | Add vim movement keys (j/k/h/l) |
| 14.4 | Add action shortcuts (y/n for confirm/reject) |
| 14.5 | Implement help overlay (? key) |
| 14.6 | Implement command mode (:commands) |

**Files:** `frontend/src/hooks/useKeyboardNav.ts`, `frontend/src/components/shared/HelpOverlay.tsx`

---

## Phase 5: Testing & Database (Deliverables 15-20)

### Deliverable 15: Integration & Testing
**Completed:** 2026-01-30

| Task | Description |
|------|-------------|
| 15.1 | Write unit tests for state machine |
| 15.2 | Write tests for confirmation flow |
| 15.3 | Write tests for persona evolution |
| 15.4 | Write E*Trade sandbox integration tests |
| 15.5 | Write gateway integration tests |
| 15.6 | Create end-to-end test script |
| 15.7 | Write README.md with setup instructions |

**Files:** `tests/`, `README.md`

---

### Deliverable 16: PostgreSQL Infrastructure
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 16.1 | Add PostgreSQL container to docker-compose.yml |
| 16.2 | Add SQLAlchemy + asyncpg to pyproject.toml |
| 16.3 | Create backend/database/__init__.py module |
| 16.4 | Implement async session management |
| 16.5 | Add database pool configuration |
| 16.6 | Implement database health check endpoint |
| 16.7 | Add Alembic for migrations |
| 16.8 | Create initial migration script |

**Files:** `docker-compose.yml`, `backend/database/`, `alembic/`

---

### Deliverable 17: Database Connection & Base Models
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 17.1 | Implement DatabaseManager singleton |
| 17.2 | Add connection pool with health monitoring |
| 17.3 | Create SQLAlchemy declarative base |
| 17.4 | Implement BaseModel with audit fields |
| 17.5 | Add soft-delete mixin |
| 17.6 | Implement connection retry logic |

**Files:** `backend/database/manager.py`, `backend/database/models/base.py`

---

### Deliverable 18: SQLAlchemy ORM Models
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 18.1 | Implement TradeProposal ORM model |
| 18.2 | Implement Order ORM model |
| 18.3 | Implement Position ORM model |
| 18.4 | Implement Quote ORM model |
| 18.5 | Implement Watchlist ORM model |
| 18.6 | Implement PersonaSnapshot ORM model |
| 18.7 | Implement TradeJournalEntry ORM model |
| 18.8 | Implement AuditLog ORM model |
| 18.9 | Implement Rule ORM model |
| 18.10 | Implement SystemLog ORM model |
| 18.11 | Add all model relationships/foreign keys |

**Files:** `backend/database/models/`

---

### Deliverable 19: Database Repositories
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 19.1 | Create BaseRepository with CRUD |
| 19.2 | Implement TradeProposalRepository |
| 19.3 | Implement OrderRepository |
| 19.4 | Implement PositionRepository |
| 19.5 | Implement QuoteRepository |
| 19.6 | Implement WatchlistRepository |
| 19.7 | Implement PersonaRepository |
| 19.8 | Implement JournalRepository |
| 19.9 | Implement AuditRepository |
| 19.10 | Implement RuleRepository |
| 19.11 | Implement LogRepository |
| 19.12 | Add repository unit tests |

**Files:** `backend/database/repositories/`, `tests/database/`

---

### Deliverable 20: Alembic Migrations
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 20.1 | Create trade_proposals migration |
| 20.2 | Create orders migration |
| 20.3 | Create positions migration |
| 20.4 | Create quotes and watchlists migration |
| 20.5 | Create persona and rules migration |
| 20.6 | Create journal and audit migration |
| 20.7 | Create system_logs migration |
| 20.8 | Add indexes for common queries |
| 20.9 | Test upgrade/downgrade cycle |

**Files:** `alembic/versions/`

---

## Phase 6: Integration (Deliverables 21-27)

### Deliverable 21: Backend Service Integration
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 21.1 | Wire ProposalManager to TradeProposalRepository |
| 21.2 | Wire ExecutionEngine to OrderRepository |
| 21.3 | Wire PositionManager to PositionRepository |
| 21.4 | Wire QuoteProvider to QuoteRepository |
| 21.5 | Wire PersonaManager to PersonaRepository |
| 21.6 | Wire TradeJournal to JournalRepository |
| 21.7 | Wire AuditLogger to AuditRepository |
| 21.8 | Wire EvolutionEngine to RuleRepository |
| 21.9 | Update service dependencies in main.py |

**Files:** `backend/trading/`, `backend/persona/`, `backend/memory/`, `backend/main.py`

---

### Deliverable 22: WebSocket Initial State Handlers
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 22.1 | Add portfolio subscribe handler with DB query |
| 22.2 | Add proposals subscribe handler with DB query |
| 22.3 | Add positions subscribe handler with DB query |
| 22.4 | Add history subscribe handler with pagination |
| 22.5 | Add logs subscribe handler with filters |
| 22.6 | Add strategy subscribe handler for rules |
| 22.7 | Add persona subscribe handler |
| 22.8 | Implement subscription manager for topics |
| 22.9 | Add rate limiting to prevent flooding |
| 22.10 | Add connection authentication |

**Files:** `backend/websocket/`, `backend/api/websocket_router.py`

---

### Deliverable 23: Data Sync Service
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 23.1 | Create SyncService base class |
| 23.2 | Implement E*Trade account sync |
| 23.3 | Implement E*Trade position sync |
| 23.4 | Implement E*Trade order status sync |
| 23.5 | Add sync scheduler (every 30s) |
| 23.6 | Add sync health metrics |
| 23.7 | Handle sync conflicts gracefully |
| 23.8 | Add manual sync trigger endpoint |

**Files:** `backend/sync/`, `backend/api/sync_router.py`

---

### Deliverable 24: New API Endpoints
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 24.1 | GET /api/portfolio - aggregate from DB |
| 24.2 | GET /api/proposals - list with filters |
| 24.3 | GET /api/positions - list with P&L calc |
| 24.4 | GET /api/history - paginated trade history |
| 24.5 | GET /api/logs - paginated system logs |
| 24.6 | GET /api/strategy/rules - list evolution rules |
| 24.7 | GET /api/persona - current persona snapshot |
| 24.8 | POST /api/config - update configuration |
| 24.9 | Add OpenAPI documentation |
| 24.10 | Add request validation |

**Files:** `backend/api/`

---

### Deliverable 25: Remove Frontend Mock Data
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 25.1 | Remove mock data from portfolioStore |
| 25.2 | Remove mock data from proposalStore |
| 25.3 | Remove mock data from historyStore |
| 25.4 | Remove mock data from logStore |
| 25.5 | Remove mock data from strategyStore |
| 25.6 | Add loading states for all stores |
| 25.7 | Add error handling for failed fetches |
| 25.8 | Add retry logic for WebSocket reconnection |

**Files:** `frontend/src/stores/`

---

### Deliverable 26: Backend Cleanup & Integration
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 26.1 | Remove all hardcoded mock data from backend |
| 26.2 | Ensure startup initializes DB connection first |
| 26.3 | Add graceful shutdown with connection draining |
| 26.4 | Add database transaction middleware |
| 26.5 | Ensure WebSocket broadcasts after DB writes |

**Files:** `backend/main.py`, `backend/middleware/`

---

### Deliverable 27: Verification & Testing
**Completed:** 2026-01-31

| Task | Description |
|------|-------------|
| 27.1 | Verify PostgreSQL container starts |
| 27.2 | Run Alembic migrations and verify tables |
| 27.3 | Verify health endpoint includes DB status |
| 27.4 | Test WebSocket initial state |
| 27.5 | Test E*Trade quote flow with DB persistence |
| 27.6 | Run full test suite |
| 27.7 | Verify frontend pages load without mock data |

**Files:** `tests/`, verification scripts

---

## Phase 7: Settings UI (Deliverables 28-31)

### Deliverable 28: Settings Configuration UI
**Completed:** 2026-02-01

| Task | Description |
|------|-------------|
| 28.1 | Define settings schema in ConfigStore |
| 28.2 | Create Trading Settings section |
| 28.3 | Create API Keys section |
| 28.4 | Create Database section |
| 28.5 | Create Messaging section |
| 28.6 | Create Server section |
| 28.7 | Wire save functionality to backend |
| 28.8 | Add config validation and dirty state |

**Files:** `frontend/src/stores/configStore.ts`, `frontend/src/app/config/page.tsx`, `frontend/src/components/config/`

**Summary:** Complete settings configuration UI with typed schema, trading/API/database/messaging/server sections, save/load functionality, and validation with dirty state tracking.

---

### Deliverable 29: ETrade OAuth Authentication UI
**Completed:** 2026-02-01

| Task | Description |
|------|-------------|
| 29.1 | Add OAuth connection status component |
| 29.2 | Implement Connect ETrade button |
| 29.3 | Display authorize URL and verifier input |
| 29.4 | Implement Complete Authentication |
| 29.5 | Add token refresh with expiry display |
| 29.6 | Implement Disconnect functionality |

**Files:** `frontend/src/components/config/ETradeAuthSection.tsx`

**Summary:** Full ETrade OAuth flow UI with connection status, connect/disconnect buttons, authorize URL display, verifier input, and token refresh with expiry display.

---

### Deliverable 30: WhatsApp QR Connection UI
**Completed:** 2026-02-01

| Task | Description |
|------|-------------|
| 30.1 | Investigate WhatsApp gateway QR implementation |
| 30.2 | Create WhatsApp API proxy endpoints |
| 30.3 | Add WhatsApp Connection section component |
| 30.4 | Implement QR code display with auto-refresh |
| 30.5 | Show connection status via WebSocket |
| 30.6 | Disconnect/reconnect functionality |

**Files:** `backend/api/whatsapp_router.py`, `frontend/src/components/config/WhatsAppSection.tsx`, `gateway/src/api.ts`

**Summary:** WhatsApp QR authentication UI with backend proxy endpoints, ASCII QR display, auto-refresh, real-time connection status via WebSocket, and disconnect/reconnect functionality.

---

### Deliverable 31: End-to-End Trade Flow Test UI
**Completed:** 2026-02-01

| Task | Description |
|------|-------------|
| 31.1 | Add System Test section/tab to config page |
| 31.2 | Create ConnectionTestPanel for health checks |
| 31.3 | Create TradeFlowTestPanel for full trade cycle |
| 31.4 | Add TestResultsDisplay with pass/fail badges |
| 31.5 | Add TestLogViewer for scrollable logs |

**Files:** `frontend/src/components/config/ConnectionTestPanel.tsx`, `frontend/src/components/config/TradeFlowTestPanel.tsx`, `frontend/src/components/config/TestResultsDisplay.tsx`, `frontend/src/components/config/TestLogViewer.tsx`

**Summary:** System test UI with connection health checks (DB, broker, WebSocket, gateway), full trade flow test panel, results display with pass/fail badges, and scrollable log viewer.

---

## Architecture Diagram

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

## Key Technologies

| Layer | Technology |
|-------|------------|
| **Backend** | Python 3.11, FastAPI, SQLAlchemy 2.0, asyncpg |
| **Database** | PostgreSQL 16, Alembic migrations |
| **Frontend** | Next.js 14, TypeScript, Zustand, Tailwind CSS |
| **Gateway** | Node.js, TypeScript, Baileys (WhatsApp), Discord.js |
| **AI** | Claude API (claude-sonnet-4-20250514) |
| **Broker** | E*Trade OAuth 1.0a API |
| **DevOps** | Docker Compose, pytest |

---

## Commit History Highlights

```
5bf0c52 [TASK_COMPLETE] 30.1-30.6: WhatsApp QR Connection UI
7c82063 Mark tasks 31.1-31.5 complete in PLAN.md
c7e276c [TASK_COMPLETE] 31.1-31.5: End-to-End Trade Flow Test UI
2cdd2bc [TASK_COMPLETE] 28.5: Create Messaging section
755b5de [TASK_COMPLETE] 28.7: Wire save functionality to backend
2efa0ab [TASK_COMPLETE] 28.8: Add config validation and dirty state
4c08ee2 [TASK_COMPLETE] 28.6: Create Server section
bf89f34 Mark task 28.4 complete in PLAN.md
a853962 [TASK_COMPLETE] 28.4: Create Database section
b6bfe15 [TASK_COMPLETE] 28.3: Create API Keys section
b48e5fe [TASK_COMPLETE] 29.1-29.6: ETrade OAuth Authentication UI
eeb828f [TASK_COMPLETE] 28.2: Create Trading Settings section
4e38f47 [TASK_COMPLETE] 28.1: Define settings schema in ConfigStore
...
```

---

## Manual Testing Checklist

The following manual verification steps remain:

- [ ] Start backend: `python -m backend.main --port 8765`
- [ ] Start gateway: `cd gateway && npm start`
- [ ] Start UI: `cd frontend && npm run dev`
- [ ] Authenticate E*Trade via OAuth flow in UI
- [ ] Connect WhatsApp via QR code scan
- [ ] Trigger manual analysis for AAPL via UI
- [ ] Verify proposal appears in UI and WhatsApp
- [ ] Confirm trade via WhatsApp message "yes"
- [ ] Verify order submitted to E*Trade sandbox
- [ ] Check `.woden-memory/trades/` for journal entry
- [ ] Wait for weekly reflection trigger
- [ ] Verify persona evolution logged with guardrails applied
- [ ] Test stop loss trigger scenario
- [ ] Test crash recovery (kill backend, restart, verify state restored)

---

*Generated by Holocron orchestration - 2026-02-01*
