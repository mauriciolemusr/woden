# Woden Trading Assistant - End-to-End Verification Checklist

This document provides a comprehensive checklist for manually verifying the Woden trading system before production deployment.

## Prerequisites

Before starting verification:

- [ ] E*Trade sandbox API credentials configured
- [ ] Claude API key configured
- [ ] WhatsApp/Discord/Telegram bot tokens configured (optional)
- [ ] Python 3.11+ installed with dependencies
- [ ] Node.js 22+ installed for gateway and frontend

## 1. Environment Setup

### Backend Setup
```bash
cd /path/to/woden
python -m venv venv
source venv/bin/activate
pip install -e ".[dev]"
```

- [ ] Virtual environment created successfully
- [ ] All dependencies installed without errors
- [ ] `pytest --collect-only` shows all tests

### Gateway Setup
```bash
cd gateway
npm install
npm run build
```

- [ ] NPM dependencies installed
- [ ] TypeScript compilation successful

### Frontend Setup
```bash
cd frontend
npm install
npm run build
```

- [ ] NPM dependencies installed
- [ ] Next.js build successful

## 2. Configuration Verification

### Environment Variables
Create `.env` from `.env.example`:

- [ ] `ETRADE_CONSUMER_KEY` set
- [ ] `ETRADE_CONSUMER_SECRET` set
- [ ] `ANTHROPIC_API_KEY` set
- [ ] `WODEN_ENV` set to "sandbox"

### Config Files
- [ ] `config/persona.yaml` exists with valid persona configuration
- [ ] `config/guardrails.yaml` exists with safety limits
- [ ] `data/config.json` exists (optional overrides)

## 3. Backend Startup

Start the backend:
```bash
python -m backend.main --port 8765
```

Verify:
- [ ] Server starts without errors
- [ ] Health check endpoint responds: `curl http://localhost:8765/health`
- [ ] WebSocket endpoint available at `ws://localhost:8765/ws`
- [ ] Logs show successful component initialization

## 4. E*Trade OAuth Flow

### Step 1: Initiate OAuth
- [ ] Navigate to `http://localhost:8765/api/auth/login`
- [ ] Request token obtained
- [ ] Redirect to E*Trade authorization page

### Step 2: Complete Authorization
- [ ] Log in to E*Trade sandbox
- [ ] Authorize the application
- [ ] Verifier code returned

### Step 3: Exchange Token
- [ ] Access token obtained
- [ ] Token stored securely
- [ ] Subsequent API calls work without re-auth

## 5. Gateway Startup

Start the gateway:
```bash
cd gateway
npm start
```

Verify:
- [ ] WebSocket server starts on port 18789
- [ ] Connection to backend established
- [ ] Log shows "Gateway ready"

## 6. Messaging Integration

### WhatsApp (if configured)
- [ ] QR code displayed in terminal
- [ ] Scan QR with WhatsApp mobile app
- [ ] Connection established
- [ ] Test message received from bot

### Discord (if configured)
- [ ] Bot appears online in server
- [ ] Bot responds to test command

### Telegram (if configured)
- [ ] Bot responds to /start command

## 7. Frontend Startup

Start the frontend:
```bash
cd frontend
npm run dev
```

Verify:
- [ ] Next.js dev server starts on port 3000
- [ ] Navigate to `http://localhost:3000`
- [ ] Terminal UI loads with proper styling
- [ ] WebSocket connection established (status indicator green)

## 8. Dashboard Verification

### Portfolio Summary
- [ ] Total value displays correctly
- [ ] Day P&L updates in real-time
- [ ] Open P&L displays correctly

### System Status
- [ ] E*Trade connection status shows "CONN"
- [ ] Claude connection status shows "READY"
- [ ] WebSocket status shows "STREAM"

### Navigation
- [ ] Number keys 1-7 switch between tabs
- [ ] Vim keys (j/k) navigate lists
- [ ] ? key shows help overlay

## 9. Trade Proposal Flow

### Trigger Analysis
- [ ] Request analysis for AAPL via UI
- [ ] Claude API called successfully
- [ ] Proposal generated with confidence score

### Proposal Display
- [ ] Proposal appears in Active Proposals panel
- [ ] Countdown timer shows correctly
- [ ] Reasoning is displayed

### Confirmation via UI
- [ ] Press 'y' to confirm
- [ ] Proposal status changes to "Confirmed"
- [ ] Order submitted to E*Trade sandbox

### Confirmation via WhatsApp
- [ ] Proposal message received on phone
- [ ] Reply "yes" to confirm
- [ ] Confirmation acknowledged

## 10. Order Execution

### Market Order
- [ ] Submit market buy order
- [ ] Order fills immediately in sandbox
- [ ] Position appears in Positions page
- [ ] Trade logged to memory

### Limit Order
- [ ] Submit limit order below market
- [ ] Order shows as "OPEN"
- [ ] Order can be cancelled

### Stop Loss
- [ ] Set stop loss on position
- [ ] Stop loss shows in position details
- [ ] (Simulate stop trigger if possible)

## 11. Position Management

### Position Display
- [ ] All positions listed correctly
- [ ] Current prices update in real-time
- [ ] P&L calculations accurate

### Close Position
- [ ] Close position via UI
- [ ] Sell order executed
- [ ] Position removed from list
- [ ] Trade history updated

## 12. Memory System

### Trade Journal
- [ ] Check `.woden-memory/trades/` directory
- [ ] JSONL files created with entries
- [ ] Hash chain intact (verify with tests)

### Pattern Recognition
- [ ] Trade triggers pattern analysis
- [ ] Patterns stored in `.woden-memory/patterns/`

### Decision Logging
- [ ] Decisions logged in `.woden-memory/decisions/`

## 13. Evolution System

### Weekly Reflection
- [ ] Trigger reflection manually or wait for schedule
- [ ] Reflection content generated
- [ ] Stored in `.woden-memory/reflections/`

### Guardrails Check
- [ ] Try to exceed position size limit
- [ ] Verify rejection with appropriate message
- [ ] Try to trade with low confidence
- [ ] Verify rejection

### Persona Snapshot
- [ ] Verify persona snapshots in `.woden-memory/persona/`
- [ ] Snapshot created before changes

## 14. Crash Recovery

### Simulate Crash
- [ ] Kill backend process (Ctrl+C)
- [ ] Restart backend
- [ ] Verify state restored
- [ ] Pending proposals recovered
- [ ] Open orders synced with broker

## 15. Logs and Audit

### Log Streaming
- [ ] Navigate to Logs page
- [ ] Real-time logs streaming
- [ ] Filter by level works
- [ ] Filter by category works

### Audit Trail
- [ ] All trades have audit entries
- [ ] Hash chain verifiable
- [ ] No gaps in sequence

## 16. Performance Check

### Response Times
- [ ] Quote fetches < 500ms
- [ ] Order submission < 2s
- [ ] UI updates < 100ms

### Memory Usage
- [ ] Backend memory stable over time
- [ ] No memory leaks detected

## 17. Security Verification

### Token Storage
- [ ] OAuth tokens encrypted at rest
- [ ] Tokens not visible in logs

### API Security
- [ ] Rate limiting active
- [ ] Invalid requests rejected

## 18. Cleanup

After verification:
- [ ] Cancel any open sandbox orders
- [ ] Close any open positions
- [ ] Clear test data if needed

## Sign-off

| Verifier | Date | Version | Result |
|----------|------|---------|--------|
| ________ | ____ | _______ | ______ |

## Notes

_Add any observations or issues discovered during verification:_

---

## Quick Reference

### Start All Services
```bash
# Terminal 1: Backend
python -m backend.main --port 8765

# Terminal 2: Gateway
cd gateway && npm start

# Terminal 3: Frontend
cd frontend && npm run dev
```

### Run Tests
```bash
# Unit tests
pytest tests/ -v

# Integration tests (requires E*Trade credentials)
ETRADE_CONSUMER_KEY=xxx ETRADE_CONSUMER_SECRET=xxx pytest tests/integration/ -v

# With coverage
pytest tests/ --cov=backend --cov-report=html
```

### Common Issues

1. **OAuth token expired**: Re-run OAuth flow via `/api/auth/login`
2. **WebSocket disconnects**: Check backend health, restart if needed
3. **Rate limit errors**: Wait 1 second between API calls
4. **Sandbox errors**: E*Trade sandbox may have different behavior than production
