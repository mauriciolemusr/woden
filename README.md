# Woden Trading Assistant

An AI-powered trading assistant that uses Claude API to analyze markets, propose trades via WhatsApp/Discord/Telegram, and execute on E*Trade after human confirmation. Features a self-evolving persona that learns from trade outcomes.

## Overview

Woden is designed for **swing trading** (days-to-weeks holding periods) with full human oversight. Every trade must be explicitly confirmed before execution.

### Core Flow

```
Market Data → Claude Analyzes → Proposes Trade → User Confirms via Phone → Executes on E*Trade → Logs & Learns → Persona Evolves
```

### Key Features

- 🤖 **AI-Powered Analysis**: Claude analyzes market conditions and generates trade proposals
- 📱 **Multi-Channel Confirmations**: Confirm trades via WhatsApp, Discord, Telegram, or Web UI
- 🔐 **Human-in-the-Loop**: No trade executes without explicit confirmation
- 📊 **Terminal UI**: Bloomberg-inspired interface with vim keybindings
- 🧠 **Self-Evolving**: Learns from outcomes, adjusts confidence, evolves strategy
- 🛡️ **Guardrails**: Safety limits prevent excessive risk and runaway evolution

## Architecture

```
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
                    └───────────────────────────┘
                                  │
              ┌───────────────────┼───────────────────┐
              │                   │                   │
     ┌────────▼────────┐ ┌───────▼───────┐ ┌────────▼────────┐
     │   E*Trade API   │ │  Claude API   │ │  .woden-memory  │
     │   (Broker)      │ │  (Analysis)   │ │  (Persistence)  │
     └─────────────────┘ └───────────────┘ └─────────────────┘
```

## Quick Start

### Prerequisites

- Python 3.11+
- Node.js 22+
- E*Trade developer account (sandbox)
- Anthropic API key

### Installation

1. **Clone and install Python dependencies:**
```bash
git clone <repository>
cd woden
python -m venv venv
source venv/bin/activate  # or `venv\Scripts\activate` on Windows
pip install -e ".[dev]"
```

2. **Install gateway dependencies:**
```bash
cd gateway
npm install
```

3. **Install frontend dependencies:**
```bash
cd frontend
npm install
```

4. **Configure environment:**
```bash
cp .env.example .env
# Edit .env with your credentials
```

Required environment variables:
```bash
ETRADE_CONSUMER_KEY=your_etrade_key
ETRADE_CONSUMER_SECRET=your_etrade_secret
ANTHROPIC_API_KEY=your_anthropic_key
WODEN_ENV=sandbox  # or "production"
```

### Running

Start all services:

```bash
# Terminal 1: Backend
python -m backend.main --port 8765

# Terminal 2: Gateway (optional, for messaging)
cd gateway && npm start

# Terminal 3: Frontend
cd frontend && npm run dev
```

Open `http://localhost:3000` to access the terminal UI.

## Trading Modes

| Mode | Description | Confirmation Required |
|------|-------------|----------------------|
| **Supervised** | Human confirms every trade | Yes |
| **Paper** | Simulated trading, no real orders | No |
| **Live** | Real money trading | Yes |

Default mode is `Supervised` for safety.

## Configuration

### Persona (`config/persona.yaml`)

Define the trading persona's traits:
```yaml
persona:
  name: "Woden"
  traits:
    risk_tolerance: 0.5      # 0-1, bounded by guardrails
    patience: 0.7            # Wait for good setups
    confidence_threshold: 0.7 # Min confidence to propose
```

### Guardrails (`config/guardrails.yaml`)

Safety limits that cannot be overridden:
```yaml
evolution:
  max_confidence_change_per_cycle: 0.1
  min_trades_before_adjustment: 10
  max_rule_changes_per_week: 3

trading:
  max_position_size_pct: 0.35
  max_daily_loss: 2500
  max_concurrent_positions: 5
  min_confidence_to_propose: 0.65
```

## UI Navigation

The terminal UI supports keyboard navigation:

| Key | Action |
|-----|--------|
| `1-7` | Switch tabs (Dashboard, Positions, History, etc.) |
| `j/k` | Move down/up in lists |
| `h/l` | Move left/right |
| `y` | Confirm proposal |
| `n` | Reject proposal |
| `?` | Show help |
| `/` | Search |
| `:` | Command mode |

## Memory System

All trading activity is persisted in `.woden-memory/`:

```
.woden-memory/
├── trades/          # Append-only trade journal (JSONL)
├── patterns/        # Recognized trading patterns
├── decisions/       # Decision log
├── reflections/     # AI reflections
├── mistakes/        # Mistake tracking
└── persona/         # Persona snapshots
    ├── current.yaml
    ├── rules.yaml
    └── confidence.yaml
```

### Hash Chain Integrity

Trade entries form a hash chain for tamper detection:
```python
entry.entry_hash = SHA256(entry_data + previous_entry.entry_hash)
```

## Testing

### Run All Tests
```bash
pytest tests/ -v
```

### Run Specific Test Suites
```bash
# Unit tests
pytest tests/test_state_machine.py -v
pytest tests/test_confirmation_flow.py -v
pytest tests/test_memory_system.py -v
pytest tests/test_guardrails.py -v

# Integration tests (requires credentials)
pytest tests/integration/ -v

# E2E tests
pytest tests/e2e/ -v
```

### Coverage Report
```bash
pytest tests/ --cov=backend --cov-report=html
open htmlcov/index.html
```

## API Endpoints

### REST API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Health check |
| `/api/auth/login` | GET | Start OAuth flow |
| `/api/auth/callback` | GET | OAuth callback |
| `/api/trade/proposals` | GET | List proposals |
| `/api/trade/proposals/{id}/confirm` | POST | Confirm proposal |
| `/api/trade/proposals/{id}/reject` | POST | Reject proposal |
| `/api/positions` | GET | List positions |
| `/api/market/quote/{symbol}` | GET | Get quote |

### WebSocket

Connect to `ws://localhost:8765/ws` for real-time updates.

Message types:
- `portfolio.update` - Portfolio value changes
- `position.update` - Position updates
- `proposal.created` - New trade proposal
- `trade.executed` - Trade execution
- `system.status` - System status

## Development

### Project Structure

```
woden/
├── backend/           # Python FastAPI backend
│   ├── api/          # REST endpoints
│   ├── broker/       # E*Trade integration
│   ├── trading/      # Trading engine
│   ├── ai/           # Claude integration
│   ├── evolution/    # Persona evolution
│   └── memory/       # Persistence
├── gateway/          # TypeScript messaging gateway
├── frontend/         # Next.js terminal UI
├── tests/            # Test suites
└── config/           # Configuration files
```

### Code Style

- Python: Black + Ruff
- TypeScript: ESLint + Prettier
- Line length: 100 characters

```bash
# Format Python
black backend/ tests/
ruff check backend/ tests/ --fix

# Format TypeScript
npm run lint --fix
```

## Deployment

### Docker Compose

```bash
docker-compose up -d
```

### Environment Variables for Production

```bash
WODEN_ENV=production
LOG_LEVEL=INFO
```

**Important**: Never use production credentials in development.

## Troubleshooting

### Common Issues

**OAuth token expired**
- Re-authenticate via `/api/auth/login`

**Rate limit errors**
- E*Trade limits: 2 requests/second
- Wait and retry automatically handled

**WebSocket disconnects**
- Check backend health
- Reconnection handled automatically with exponential backoff

**Sandbox behavior differs**
- E*Trade sandbox may have different behavior
- Always verify in sandbox before production

### Logs

Logs are structured JSON:
```bash
# View logs
tail -f logs/woden.log | jq .

# Filter by level
tail -f logs/woden.log | jq 'select(.level == "ERROR")'
```

## Security

- OAuth tokens encrypted at rest using AES-256-GCM
- No credentials logged
- Rate limiting enforced
- API authentication required

## Contributing

1. Fork the repository
2. Create a feature branch
3. Write tests for new functionality
4. Ensure all tests pass
5. Submit a pull request

## License

MIT License - see LICENSE file for details.

## Disclaimer

**This software is for educational purposes only.** Trading involves significant risk of loss. Past performance is not indicative of future results. The authors are not responsible for any financial losses incurred through use of this software. Always consult a qualified financial advisor before making investment decisions.

---

Built with ❤️ using Claude, FastAPI, Next.js, and E*Trade API.
