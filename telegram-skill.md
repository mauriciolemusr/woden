# Telegram Integration Skill

A reusable pattern for adding Telegram as a bidirectional communication channel to an autonomous agent system. Covers inbound chat, outbound alerts, inline-keyboard confirmations, and trade/schedule approval flows.

---

## 1. Overview

This skill wires a Telegram bot into an agent's messaging infrastructure. Once integrated, the agent can:

- **Send alerts** to the user: position events, trade proposals, heartbeat summaries, schedule proposals
- **Receive commands** from the user: `/status`, `/stop`, `/help`, free-form chat
- **Handle confirmations** via inline buttons (CONFIRM / REJECT) or plain text (`yes` / `no`)
- **Gate trade execution** behind user approval, with configurable timeout and mobile-forward delay

### High-level architecture

```
Agent (Python)
    │
    ├── ApprovalGate       ← blocks execution pending user reply
    ├── TelegramAlertService  ← rate-limited proactive alerts
    └── MessageRouter      ← WebSocket client to gateway
            │
            │  ws://gateway:18789
            ▼
    TypeScript Gateway (server.ts)
            │
            └── TelegramBot (bot.ts)
                    │
                    │  Telegram Bot API (long polling)
                    ▼
            Telegram User (mobile / desktop)
```

**Data flows:**

| Direction | Path |
|---|---|
| Outbound (agent → user) | MessageRouter → WS queue → gateway → `bot.telegram.sendMessage()` |
| Inbound (user → agent) | Telegram → long poll → gateway handler → WS → MessageRouter callback → agent |
| Confirmation | User clicks button / types → gateway → `confirmation.response` WS msg → ConfirmationRouter → ApprovalGate.approve/reject |

---

## 2. Dependencies

### TypeScript (gateway)

```json
{
  "dependencies": {
    "telegraf": "^4.x",
    "ws": "^8.x"
  }
}
```

`telegraf` provides the bot framework and `Markup` helper for inline keyboards.

### Python (backend)

```
websockets>=12.0
httpx>=0.27          # for direct HTTP calls to the gateway REST API
asyncio              # stdlib
```

---

## 3. Setup

### 3.1 Create the bot

1. Open Telegram, message `@BotFather`
2. `/newbot` → choose a name and username
3. Copy the token (format: `123456789:ABCdef...`)

### 3.2 Get your chat ID

Send any message to the bot, then call:

```
https://api.telegram.org/bot<TOKEN>/getUpdates
```

The `message.chat.id` field is your `TELEGRAM_CHAT_ID`.

### 3.3 Environment variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `TELEGRAM_TOKEN` | yes | — | Bot token from BotFather |
| `TELEGRAM_CHAT_ID` | yes | — | Numeric ID of your chat with the bot |
| `TELEGRAM_USERS` | no | (allow all) | Comma-separated allowlist of Telegram user IDs |
| `TRADE_APPROVAL_TIMEOUT_MINUTES` | no | `10` | Minutes before a pending trade proposal expires |
| `MOBILE_FORWARD_DELAY_MINUTES` | no | `0` | Minutes to wait before forwarding proposal to mobile (0 = immediate) |
| `TELEGRAM_MAX_ALERTS_PER_HOUR` | no | `10` | Rate limit for proactive alerts |
| `GATEWAY_API_URL` | no | `http://gateway:18790` | Base URL for the gateway's REST API |

---

## 4. Gateway Layer (TypeScript)

**File:** `gateway/src/telegram/bot.ts`

### 4.1 Bot initialization

```typescript
import { Telegraf, Markup } from 'telegraf';

export class TelegramBot {
  private bot: Telegraf;
  private allowedUsers: Set<string>;
  private wsServer: WebSocketServer;
  private pendingProposals: Map<string, { proposalId: string; chatId: number; messageId?: number }>;
  private pendingSchedules: Map<string, { jobId: string; chatId: number; messageId?: number }>;

  constructor(token: string, allowedUsers: string[], wsServer: WebSocketServer) {
    this.bot = new Telegraf(token);
    this.allowedUsers = new Set(allowedUsers);
    this.wsServer = wsServer;

    // Register with the WebSocket server
    this.wsServer.registerPlatform('telegram', 'disconnected');
    this.wsServer.registerOutboundHandler('telegram', this.handleOutboundMessage.bind(this));

    this.setupMiddleware();
    this.setupHandlers();
  }
}
```

### 4.2 User allowlist middleware

Every incoming update is checked against an allowlist before processing:

```typescript
this.bot.use(async (ctx, next) => {
  const userId = ctx.from?.id?.toString();
  if (!userId || !this.isAllowedUser(userId)) return;
  return next();
});

private isAllowedUser(userId: string): boolean {
  if (this.allowedUsers.size === 0) return true; // allow all if unset
  return this.allowedUsers.has(userId);
}
```

### 4.3 Commands

| Command | Description |
|---|---|
| `/start` | Welcome message, usage guide |
| `/status` | Backend connectivity status |
| `/help` | How to confirm/reject, command list |
| `/stop` | Sends stop signal to backend — agent halts at next checkpoint |

```typescript
this.bot.command('stop', async (ctx) => {
  this.wsServer.sendStopSignal();
  await ctx.reply('Stop signal sent — agent will halt at the next checkpoint.');
});
```

### 4.4 Starting the bot

```typescript
async start(): Promise<void> {
  // Verify token validity before entering the polling loop
  await this.bot.telegram.getMe();

  // bot.launch() never resolves — do NOT await it
  this.launchPromise = this.bot.launch({ dropPendingUpdates: true });
  this.launchPromise.catch((error) => {
    if (!this.isShuttingDown) {
      logger.error('Telegram polling error', { error });
      this.wsServer.updatePlatformStatus('telegram', 'error', 'Polling failed');
    }
  });

  this.wsServer.updatePlatformStatus('telegram', 'connected');
}
```

> **Important:** `bot.launch()` runs a long-polling loop and never resolves. Fire it and catch errors — never `await` it.

### 4.5 Outbound message routing

The gateway's WebSocket server calls the registered outbound handler when the backend sends a `message.outbound` frame. The handler inspects the message content to decide which send path to use:

```typescript
private handleOutboundMessage(message: OutboundMessage): void {
  const chatId = parseInt(message.chatId, 10);

  const isSchedule = message.content.includes('Woden wants to schedule');
  const isProposal = message.content.includes('TRADE PROPOSAL');

  if (isSchedule && schedJobId) {
    this.sendScheduleProposalMessage(chatId, message.content, schedJobId);
  } else if (isProposal && proposalId) {
    this.sendProposalMessage(chatId, message.content, proposalId);
  } else {
    this.sendMessage(chatId, message.content);
  }
}
```

---

## 5. Backend Layer (Python)

### 5.1 MessageRouter — WebSocket client

**File:** `backend/messaging/router.py`

`MessageRouter` is the Python-side WebSocket client that connects to the TypeScript gateway. It maintains the connection with automatic reconnection, queues outbound messages, and dispatches inbound messages to registered callbacks.

```python
class MessageRouter:
    def __init__(
        self,
        gateway_url: str = "ws://localhost:18789",
        reconnect_interval: float = 5.0,
        max_reconnect_attempts: int = 10,
    ):
        self._message_queue: asyncio.Queue = asyncio.Queue()
        self._message_callbacks: list[MessageCallback] = []
        self._confirmation_callbacks: list[ConfirmationCallback] = []

    async def start(self) -> None:
        asyncio.create_task(self._connection_loop())
        asyncio.create_task(self._message_sender_loop())
```

**Key methods:**

```python
# Send a plain text message
await router.send_message(Platform.TELEGRAM, recipient_id, chat_id, content)

# Send a trade proposal notification (gateway formats + adds CONFIRM/REJECT buttons)
await router.send_trade_proposal(
    proposal_id, symbol, side, quantity, price,
    confidence, reasoning, expires_at,
    recipients=[(Platform.TELEGRAM, chat_id)]
)

# Forward a proposal directly via gateway REST API (for mobile-forward timer)
await router.forward_proposal_to_telegram(proposal_id, tool_input)

# Register callbacks
router.register_message_callback(handle_inbound)
router.register_confirmation_callback(handle_confirmation)
```

### 5.2 TelegramAlertService — rate-limited alerts

**File:** `backend/messaging/alert_service.py`

Wraps `MessageRouter` with rate limiting and deduplication for proactive alerts.

```python
class TelegramAlertService:
    """
    - Rate limit: TELEGRAM_MAX_ALERTS_PER_HOUR (default 10) per 1-hour sliding window
    - Dedup: same (alert_type, symbol) pair suppressed for 15 minutes
    - Pending queue: alerts queued if gateway is down, drained every 30s
    """

    async def alert_stop_loss(self, symbol, current_price, stop_price, quantity, pnl=None)
    async def alert_target_hit(self, symbol, current_price, target_price, quantity, pnl=None)
    async def alert_position_move(self, symbol, current_price, entry_price, move_pct, quantity)
    async def alert_daily_suggestion_unseen(self)
    async def alert_heartbeat_summary(self, schedule_type, content)
    async def alert_schedule_proposal(self, job_id, schedule_type, trigger, run_at, ...)
    async def alert_broker_disconnected(self, reason, authorize_url=None)
```

### 5.3 ConfirmationRouter — routes replies to the approval gate

**File:** `backend/messaging/confirmation_handler.py`

Registered as a `MessageRouter` callback. When a Telegram message arrives that parses as a confirmation (`y` / `n` / `yes` / `no` etc.), it routes to the correct gate:

```python
class ConfirmationRouter:
    def __init__(self, approval_gate: ApprovalGate): ...

    async def handle_inbound(self, message: InboundMessage) -> bool:
        if message.platform != Platform.TELEGRAM:
            return False

        parsed = parse_confirmation_reply(message.content)
        if not parsed["is_confirmation"]:
            return False

        # 1. Try trade approval first
        proposal_id = self._match_proposal(parsed["proposal_number"])
        if proposal_id:
            if parsed["approved"]:
                await self._gate.approve(proposal_id, source="telegram")
            else:
                await self._gate.reject(proposal_id, reason="Rejected via telegram")
            return True

        # 2. Try schedule approval
        # ... checks custom job store, approves/rejects most recent pending schedule

        return False
```

---

## 6. Inbound Message Flow

```
User types in Telegram
    → Telegram Bot API (long polling)
    → TelegramBot.handleTextMessage()
        → check allowlist
        → parseConfirmationResponse(content)
        → if confirmation AND pending proposal:
            wsServer.sendConfirmationResponse(proposalId, confirmed, userId, 'telegram')
        → else:
            wsServer.sendInboundMessage(createInboundMessage('telegram', ...))
    → WebSocket → MessageRouter._handle_inbound_message()
    → MessageRouter._message_callbacks → ConfirmationRouter.handle_inbound()
                                        → (or agent message handler)
```

Non-confirmation messages are tagged `[Telegram] <content>` before being passed to the agent, so the agent knows the message originated from mobile.

---

## 7. Outbound Message Flow

```
Agent / alert service
    → MessageRouter.send_message() or TelegramAlertService._do_send()
    → _message_queue.put({ type: "message.outbound", message: { ... } })
    → _message_sender_loop() drains queue
    → WebSocket → gateway handleBackendMessage()
    → handleOutboundMessage() → outboundHandlers.get("telegram")
    → TelegramBot.handleOutboundMessage()
        → detect message type (plain / proposal / schedule)
        → bot.telegram.sendMessage(chatId, content, [keyboard])
```

---

## 8. Approval/Confirmation Flow

### Full lifecycle for a trade proposal

```
1. Agent calls place_order tool
2. ApprovalGate.requires_approval("place_order") → True
3. ApprovalGate.create_proposal(tool_name, tool_input)
   → stores Proposal with asyncio.Event
   → broadcasts "approval_required" via WebSocket to frontend
   → starts _mobile_forward_timer (delay = MOBILE_FORWARD_DELAY_MINUTES)
4. _mobile_forward_timer fires → MessageRouter.forward_proposal_to_telegram()
   → POST gateway/api/telegram/proposal
   → TelegramBot.sendProposalMessage(chatId, content, proposalId)
   → Telegram message with [CONFIRM] [REJECT] inline keyboard
5. User clicks CONFIRM
   → TelegramBot.handleCallbackQuery()
   → wsServer.sendConfirmationResponse(proposalId, true, userId, 'telegram')
   → MessageRouter._handle_confirmation_response()
   → ConfirmationRouter.handle_inbound() (or direct callback)
   → ApprovalGate.approve(proposalId, source="telegram")
   → proposal._resolved.set()
6. Agent's await ApprovalGate.wait_for_resolution(proposalId) unblocks
   → status == "approved" → execute trade
```

### Sequence for text-based confirmation

Same as above at step 5, but via `handleTextMessage`:

```typescript
const confirmResponse = parseConfirmationResponse(content);
if (confirmResponse.isConfirmation && hasPending) {
  this.handleConfirmationResponse(chatId, userId, confirmResponse.confirmed, confirmResponse.modifiedQuantity);
  await ctx.reply(confirmResponse.confirmed ? 'Trade confirmed' : 'Trade rejected');
}
```

---

## 9. Interactive Elements

### Inline keyboard — trade proposal

```typescript
const keyboard = Markup.inlineKeyboard([
  Markup.button.callback('CONFIRM', `confirm:${proposalId}`),
  Markup.button.callback('REJECT',  `reject:${proposalId}`)
]);
await this.bot.telegram.sendMessage(chatId, content, keyboard);
```

Callback data prefixes:

| Prefix | Meaning |
|---|---|
| `confirm:<id>` | User confirmed trade proposal |
| `reject:<id>` | User rejected trade proposal |
| `sched_approve:<id>` | User approved custom schedule job |
| `sched_reject:<id>` | User rejected custom schedule job |

### Editing the message after response

After a button press, the original message is edited to reflect the outcome (removes the keyboard, shows result):

```typescript
await ctx.editMessageText(
  `Trade ${proposalId} CONFIRMED by ${this.formatUserName(callbackQuery.from)}`
);
await ctx.answerCbQuery('Trade CONFIRMED');
```

If editing fails (message already edited or too old), the error is silently swallowed — the confirmation was already processed.

### Inline keyboard — schedule proposal

```typescript
const keyboard = Markup.inlineKeyboard([
  Markup.button.callback('✅ APPROVE', `sched_approve:${jobId}`),
  Markup.button.callback('❌ REJECT',  `sched_reject:${jobId}`)
]);
```

---

## 10. Notification Types

| Type | Trigger | Has Buttons |
|---|---|---|
| Trade proposal | Agent calls gated trade tool | Yes — CONFIRM / REJECT |
| Execution result | Order filled | No |
| Stop-loss triggered | Price crosses stop | No |
| Take-profit hit | Price reaches target | No |
| Position move (5%+) | Large unrealized move | No |
| Heartbeat summary | End of each agent cycle | No |
| Schedule proposal | Agent proposes new job | Yes — APPROVE / REJECT |
| Broker disconnected | Auth token expired | No |
| Daily suggestion unseen | Suggestion not opened by EOD | No |

---

## 11. Rate Limiting & Deduplication

Implemented in `TelegramAlertService`:

```python
TELEGRAM_MAX_ALERTS_PER_HOUR = int(os.environ.get("TELEGRAM_MAX_ALERTS_PER_HOUR", "10"))
_dedup_cooldown_seconds = 900  # 15 minutes

async def _send_alert(self, alert_type: str, symbol: str, content: str) -> bool:
    now = time.time()

    # Dedup: skip if same (alert_type, symbol) was sent within 15 min
    dedup_key = (alert_type, symbol)
    last_sent = self._dedup.get(dedup_key)
    if last_sent and (now - last_sent) < self._dedup_cooldown_seconds:
        return False

    # Rate limit: sliding 1-hour window
    self._prune_timestamps(now)       # drops entries older than 3600s
    if len(self._sent_timestamps) >= TELEGRAM_MAX_ALERTS_PER_HOUR:
        return False

    success = await self._do_send(content)
    if success:
        self._sent_timestamps.append(now)
        self._dedup[dedup_key] = now
    return success
```

A background `_drain_loop` runs every 30 seconds to retry alerts that failed while the gateway was down.

---

## 12. Confirmation Parsing

**File:** `backend/messaging/confirmation_handler.py` (Python) and `gateway/src/types/messages.ts` (TypeScript — shared logic)

### Autocorrect map (phone keyboard mistakes)

```python
AUTOCORRECT_MAP = {
  "ues": "yes", "tes": "yes", "yea": "yes", "yew": "yes",
  "yee": "yes", "yer": "yes", "ye": "yes",  "ya": "yes",
  "mo": "no",   "ni": "no",   "np": "no",   "bo": "no",
}
```

### Approve patterns

```
yes, y, confirm, do it, go, execute, approved, approve, ok, okay,
yep, yup, affirmative, proceed
```

### Reject patterns

```
no, n, reject, cancel, stop, don't, nope, negative, abort, decline
```

### Numbered proposals

When multiple proposals are pending, the user can prefix with a number:

```
2y        → approve proposal #2
1 no      → reject proposal #1
3 reject  → reject proposal #3
```

```python
_PREFIX_PATTERN = re.compile(r"^(\d+)\s*([ynYN]|yes|no|approve|reject)\s*$", re.IGNORECASE)
```

Without a number, the most recent pending proposal is targeted.

### Modified quantity

The user can approve and change the quantity in one message:

```
yes 50          → approve, use qty 50
confirm 25 shares → approve, use qty 25
```

---

## 13. Configuration Reference

All values read from environment at startup. No runtime changes.

| Variable | Type | Default | Description |
|---|---|---|---|
| `TELEGRAM_TOKEN` | string | required | Bot token from BotFather |
| `TELEGRAM_CHAT_ID` | string | required | Numeric chat ID for outbound messages |
| `TELEGRAM_USERS` | string | (allow all) | Comma-separated numeric user IDs for allowlist |
| `TRADE_APPROVAL_TIMEOUT_MINUTES` | int | `10` | Proposal expiry window |
| `MOBILE_FORWARD_DELAY_MINUTES` | int | `0` | Delay before forwarding proposal to Telegram (0 = immediate) |
| `TELEGRAM_MAX_ALERTS_PER_HOUR` | int | `10` | Proactive alert rate cap |
| `GATEWAY_API_URL` | string | `http://gateway:18790` | Gateway base URL for REST calls |

The backend config manager maps `telegram.chat_id` and `telegram.token` to their env vars and can persist them in the database:

```python
_CONFIG_KEY_TO_ENV = {
    "telegram.chat_id": "TELEGRAM_CHAT_ID",
    "telegram.token":   "TELEGRAM_TOKEN",
}
```

---

## 14. Reconnect & Error Handling

### Gateway reconnect (TypeScript)

```typescript
const RECONNECT_INITIAL_DELAY_MS = 1000;
const RECONNECT_MAX_DELAY_MS     = 30000;
const RECONNECT_MULTIPLIER       = 2;

// Exponential backoff: 1s → 2s → 4s → ... → 30s (capped)
this.reconnectDelay = Math.min(
  this.reconnectDelay * RECONNECT_MULTIPLIER,
  RECONNECT_MAX_DELAY_MS
);
```

A 30-second heartbeat ping/pong keeps the backend↔gateway WebSocket alive.

### Backend reconnect (Python)

```python
# MessageRouter._connection_loop
delay = self.reconnect_interval * min(self._reconnect_attempts, 5)
# max effective delay = reconnect_interval * 5 (default: 5s * 5 = 25s)
```

### Proposal timeout

`ApprovalGate` starts a `_timeout_watcher` task for every proposal. If neither approved nor rejected within `TRADE_APPROVAL_TIMEOUT_MINUTES`, the proposal moves to `expired` and the asyncio.Event is set so the agent unblocks and can handle the expiry.

### Fallback to plain text

If sending a proposal with an inline keyboard fails (e.g., Telegram API error), the handler falls back to a plain-text message:

```typescript
this.sendProposalMessage(chatId, content, proposalId).catch(() => {
  this.sendMessage(chatId, content);
});
```

---

## 15. Key Files (Woden reference implementation)

| File | Description |
|---|---|
| `gateway/src/telegram/bot.ts` | Bot class, handlers, inline keyboards (572 lines) |
| `gateway/src/server.ts` | WebSocket coordination between backend and platform bots |
| `gateway/src/types/messages.ts` | Shared message types, `parseConfirmationResponse`, formatters |
| `backend/messaging/router.py` | Python WebSocket client + outbound queue + callback dispatch |
| `backend/messaging/alert_service.py` | Rate-limited proactive alert methods |
| `backend/messaging/confirmation_handler.py` | `parse_confirmation_reply`, `ConfirmationRouter`, `handle_telegram_chat` |
| `backend/trading/approval_gate.py` | Asyncio-event-based trade gating, timeout, mobile forward |
| `backend/config.py` | Config singleton, env var mapping, DB persistence |
