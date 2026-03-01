"""
Woden v2 — Chat API Router

POST /api/chat    — Send a message to Woden, triggers agent loop
GET  /api/chat/history — Retrieve conversation history
"""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.ai.agent import AgentEvent, run_agent
from backend.ai.context_builder import build_agent_context, load_memory_files
from backend.ai.tools import get_available_tools
from backend.ai.tools.messaging import execute_send_telegram
from backend.heartbeat.runner import _format_tool_activity
from backend.db.connection import get_db
from backend.db.repositories.conversation_repo import ConversationRepository

logger = logging.getLogger("woden")

router = APIRouter()

# Single-user: one lock
_agent_lock = asyncio.Lock()

# Namespace for deterministic session UUIDs (fixed, never changes)
_SESSION_NAMESPACE = uuid.UUID("a1b2c3d4-e5f6-7890-abcd-ef1234567890")


def _get_session_id() -> uuid.UUID:
    """
    Deterministic daily session ID. Rolls at 4am ET (before pre-market).

    Same trading day + app restart = same session (no orphaning).
    Before 4am ET counts as the previous day's session.
    """
    et = datetime.now(ZoneInfo("America/Chicago"))
    if et.hour < 4:
        et = et - timedelta(days=1)
    return uuid.uuid5(_SESSION_NAMESPACE, et.strftime("%Y-%m-%d"))


def _get_session_id_for_date(date) -> uuid.UUID:
    """Get the deterministic session ID for a specific date."""
    return uuid.uuid5(_SESSION_NAMESPACE, date.strftime("%Y-%m-%d"))


def _get_ws_manager():
    """Get the WebSocket manager from app state (lazy to avoid circular imports)."""
    from backend.main import app_state
    return app_state.websocket_manager


# ---- Request / Response schemas ----

class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    status: str
    message_id: str


class HistoryMessage(BaseModel):
    id: str
    role: str
    content: str | None
    message_type: str
    tool_calls: dict | None = None
    created_at: str


class HistoryResponse(BaseModel):
    messages: list[HistoryMessage]


# ---- Helpers ----

def _db_messages_to_conversation_history(
    db_messages: list,
) -> list[dict]:
    """
    Convert DB ConversationMessageModel rows into the list[dict] format
    expected by run_agent (Claude messages API shape).

    Only includes user/assistant chat messages + the single most recent
    heartbeat message. Older heartbeat turns create conversational inertia
    from stale autonomous plans — last_cycle.md in the system prompt already
    captures heartbeat context comprehensively.
    """
    # First pass: find index of the most recent heartbeat message
    latest_heartbeat_idx = None
    for i, msg in enumerate(db_messages):
        if (
            msg.role in ("user", "assistant")
            and msg.message_type == "heartbeat"
            and msg.content
        ):
            latest_heartbeat_idx = i

    # Second pass: build history, keeping only the most recent heartbeat
    history: list[dict] = []
    for i, msg in enumerate(db_messages):
        if msg.role not in ("user", "assistant"):
            continue
        if msg.message_type == "heartbeat":
            if i != latest_heartbeat_idx:
                continue  # Skip all but the most recent heartbeat
        elif msg.message_type != "chat":
            continue
        if not msg.content:
            continue
        history.append({"role": msg.role, "content": msg.content})
    return history


async def _build_context(conversation_summary: str | None = None) -> dict:
    """Build the context dict for run_agent from live data sources."""
    context: dict = {}

    # Memory files (always available, filesystem-based)
    context["memory_files"] = load_memory_files()

    # Conversation summary for dropped messages / cross-session continuity
    if conversation_summary:
        context["conversation_summary"] = conversation_summary

    # Positions, account, market state — best-effort from broker
    try:
        from backend.main import app_state
        from backend.ai.tools.broker import is_broker_connected

        context["broker_connected"] = await is_broker_connected()

        if app_state.broker_client:
            try:
                account = await app_state.broker_client.get_account_balance()
                context["account"] = account
            except Exception:
                pass
            try:
                from backend.broker.accounts import AccountOperations
                from backend.ai.tools.broker import _account_id_key
                if _account_id_key:
                    ops = AccountOperations(app_state.broker_client)
                    portfolio = await ops.get_portfolio(_account_id_key)
                    context["positions"] = [
                        {
                            "symbol": p.symbol,
                            "quantity": float(p.quantity),
                            "current_price": float(p.current_price),
                            "avg_cost": float(p.average_cost),
                            "unrealized_pnl": float(p.pnl),
                            "pnl_percent": float(p.pnl_percent),
                            "market_value": float(p.market_value),
                            "day_pnl": float(p.day_pnl),
                        }
                        for p in portfolio.positions
                    ]
            except Exception:
                pass

            # Enrich positions with days_held from DB
            if "positions" in context and context["positions"]:
                try:
                    from datetime import datetime, timezone
                    from backend.db.repositories.position_repo import PositionRepository
                    async with get_db() as db_session:
                        repo = PositionRepository(db_session)
                        db_positions = await repo.get_open()
                        ages = {}
                        now = datetime.now(timezone.utc)
                        for p in db_positions:
                            if p.opened_at:
                                opened = p.opened_at if p.opened_at.tzinfo else p.opened_at.replace(tzinfo=timezone.utc)
                                ages[p.symbol] = (now - opened).days
                        for pos in context["positions"]:
                            sym = pos.get("symbol")
                            if sym and sym in ages:
                                pos["days_held"] = ages[sym]
                except Exception:
                    pass

        # Market status — use calendar directly (quote_provider has no get_market_status)
        try:
            from backend.market.calendar import get_market_calendar
            calendar = get_market_calendar()
            market_status = calendar.get_market_status()
            context["market_state"] = {
                "is_open": market_status.is_open,
                "session": market_status.session.value,
                "next_open": market_status.next_open,
                "next_close": market_status.next_close,
                "is_holiday": market_status.is_holiday,
                "holiday_name": market_status.holiday_name,
            }
        except Exception:
            pass
    except ImportError:
        pass

    return context


# ---- Summarization ----

_summarize_lock = asyncio.Lock()


async def _get_or_inherit_summary(session_id: uuid.UUID) -> str | None:
    """Get summary for current session, or inherit from the most recent prior session."""
    async with get_db() as session:
        repo = ConversationRepository(session)
        summary = await repo.get_session_summary(session_id)
        if summary:
            return summary

    # Look back up to 7 days for a prior session's summary
    today = datetime.now(ZoneInfo("America/Chicago")).date()
    for days_back in range(1, 8):
        prior_date = today - timedelta(days=days_back)
        prior_id = _get_session_id_for_date(prior_date)
        async with get_db() as session:
            repo = ConversationRepository(session)
            prior_summary = await repo.get_session_summary(prior_id)
            if prior_summary:
                return prior_summary
    return None


async def _summarize_dropped_messages(
    session_id: uuid.UUID,
    dropped: list[dict],
) -> None:
    """
    Background task: summarize dropped messages and save to DB.

    Uses Sonnet for quality — these summaries bridge context across
    long sessions and daily boundaries. Cost: ~$0.01/call.
    """
    if _summarize_lock.locked():
        return  # Another summarization in progress, skip

    async with _summarize_lock:
        try:
            from backend.ai.client import get_claude_client

            # Build a compact transcript of the dropped messages
            transcript_lines = []
            for msg in dropped:
                role = msg.get("role", "?")
                content = msg.get("content", "")
                if isinstance(content, str) and content.strip():
                    # Truncate long individual messages
                    if len(content) > 500:
                        content = content[:500] + "..."
                    transcript_lines.append(f"{role}: {content}")

            if not transcript_lines:
                return

            transcript = "\n".join(transcript_lines)
            # Cap the transcript we send for summarization
            if len(transcript) > 6000:
                transcript = transcript[:6000] + "\n...[truncated]"

            client = await get_claude_client()
            response = await client.complete(
                system_prompt=(
                    "You are summarizing an earlier portion of a conversation "
                    "between a user and Woden, a financial AI trading assistant. "
                    "Capture key topics discussed, any trading decisions or analysis, "
                    "and important facts mentioned. Be concise (3-5 sentences max). "
                    "Focus on information that would be useful for continuing the conversation."
                ),
                user_message=f"Summarize this conversation excerpt:\n\n{transcript}",
                max_tokens=300,
                temperature=0.3,
            )
            await client.close()

            summary_text = response.content.strip()
            if not summary_text:
                return

            # Append to any existing summary for this session
            async with get_db() as session:
                repo = ConversationRepository(session)
                existing = await repo.get_session_summary(session_id)
                if existing:
                    summary_text = f"{existing}\n\n{summary_text}"
                    # Cap total summary length
                    if len(summary_text) > 2000:
                        summary_text = summary_text[-2000:]

                from backend.ai.token_budget import estimate_tokens
                await repo.save_session_summary(
                    session_id=session_id,
                    summary=summary_text,
                    messages_summarized=len(dropped),
                    token_estimate=estimate_tokens(summary_text),
                )

            logger.info(
                f"Summarized {len(dropped)} dropped messages for session {session_id}"
            )

        except Exception:
            logger.exception("Failed to summarize dropped messages")


# ---- Endpoints ----

@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    """
    Send a message to Woden.

    Runs the agent loop (Claude + tools), streams events over WebSocket,
    saves both user and assistant messages, and returns when complete.
    Only one agent call at a time — concurrent requests get 429.
    """
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    if _agent_lock.locked():
        raise HTTPException(
            status_code=429,
            detail="Woden is already processing a message. Try again shortly.",
        )

    async with _agent_lock:
        ws = _get_ws_manager()

        # 1. Save the user message
        async with get_db() as session:
            repo = ConversationRepository(session)
            user_msg = await repo.add_message(
                session_id=_get_session_id(),
                role="user",
                message_type="chat",
                content=req.message,
            )
            user_msg_id = str(user_msg.id)

        # Broadcast user message event
        if ws:
            await ws.broadcast_event("system", {
                "event": "user_message",
                "message_id": user_msg_id,
                "content": req.message,
            })

        # 2. Load conversation history with token-aware windowing
        async with get_db() as session:
            repo = ConversationRepository(session)
            db_messages = await repo.get_recent_messages(
                session_id=_get_session_id(), limit=50,
            )
        all_history = _db_messages_to_conversation_history(db_messages)

        from backend.ai.token_budget import select_messages_within_budget
        conversation_history, dropped, tokens_used = select_messages_within_budget(
            all_history,
        )
        if dropped:
            logger.debug(
                f"Token windowing: kept {len(conversation_history)} msgs "
                f"(~{tokens_used} tokens), dropped {len(dropped)} older msgs"
            )

        # Trigger background summarization if enough messages were dropped
        current_session = _get_session_id()
        if dropped and len(dropped) > 5:
            asyncio.create_task(
                _summarize_dropped_messages(current_session, dropped)
            )

        # 3. Build context (with conversation summary for continuity)
        summary = await _get_or_inherit_summary(current_session)
        context = await _build_context(conversation_summary=summary)

        # 4. Set up event callback → WebSocket streaming
        # Collect tool activity for end-of-cycle summary (item 10: no per-tool Telegram spam)
        _cycle_tools: list[str] = []
        _cycle_key_results: list[str] = []
        _IMMEDIATE_TG_TOOLS = {"place_order", "place_option_order", "set_alert", "consult_mimir", "stress_test_mimir"}

        async def on_event(event: AgentEvent) -> None:
            if ws is None:
                return
            payload: dict = {
                "tool_name": event.tool_name,
                "name": event.tool_name,  # alias for frontend compatibility
                "tool_call_id": event.tool_call_id,
                **event.data,
            }
            await ws.broadcast_event(event.type, payload)

            # Track tool calls for summary; only send immediate Telegram for critical tools
            if event.type == "tool_start" and event.tool_name:
                tool_name = event.tool_name
                _cycle_tools.append(tool_name)
                if tool_name in _IMMEDIATE_TG_TOOLS and tool_name != "send_telegram_message":
                    tool_input = event.data.get("input", {})
                    msg = _format_tool_activity(tool_name, tool_input)
                    asyncio.create_task(execute_send_telegram({"message": msg}))
            elif event.type == "tool_end" and event.tool_name:
                preview = event.data.get("result_preview", "")[:100]
                if preview and event.tool_name in _IMMEDIATE_TG_TOOLS:
                    _cycle_key_results.append(f"{event.tool_name}: {preview}")

        # 5. Run the agent (reuse the startup AI client if available)
        from backend.main import app_state
        ai_client = app_state.ai_client

        # Only include broker tools when broker is authenticated
        from backend.ai.tools.broker import is_broker_connected
        broker_ok = await is_broker_connected()
        tools, tool_executors = get_available_tools(broker_connected=broker_ok)

        try:
            result = await run_agent(
                user_message=req.message,
                conversation_history=conversation_history,
                context=context,
                tools=tools,
                tool_executors=tool_executors,
                on_event=on_event,
                client=ai_client,
                approval_gate=app_state.approval_gate,
            )
        except Exception as e:
            logger.exception("Agent run failed")
            if ws:
                await ws.broadcast_event("error", {"message": str(e)})
            raise HTTPException(status_code=500, detail="Agent execution failed")

        # 6. Stream final response chunk over WebSocket
        if ws and result.response:
            await ws.broadcast_event("response_chunk", {
                "content": result.response,
                "done": True,
            })

        # Always signal completion (handles empty response too)
        if ws:
            await ws.broadcast_event("system", {
                "event": "response_complete",
                "done": True,
            })

        # Send ONE cycle summary to Telegram (replaces per-tool spam)
        if _cycle_tools and "send_telegram_message" not in result.tools_called:
            unique_tools = list(dict.fromkeys(_cycle_tools))
            summary_lines = [f"🔧 Cycle: {len(_cycle_tools)} tool calls ({len(unique_tools)} unique)"]
            summary_lines.append(f"Tools: {', '.join(unique_tools[:10])}")
            if _cycle_key_results:
                summary_lines.append("Key: " + " | ".join(_cycle_key_results[:3]))
            asyncio.create_task(execute_send_telegram({"message": "\n".join(summary_lines)}))

        # Mirror response to Telegram (Telegram is the primary interface)
        is_from_telegram = req.message.startswith("[Telegram]")
        if result.response and not is_from_telegram and "send_telegram_message" not in result.tools_called:
            asyncio.create_task(execute_send_telegram({"message": result.response}))

        # 7. Save assistant response
        tool_calls_data = None
        if result.tools_called:
            tool_calls_data = {
                "tools": result.tools_called,
                "events": [
                    {
                        "type": e.type,
                        "tool_name": e.tool_name,
                        "tool_call_id": e.tool_call_id,
                        "data": e.data,
                    }
                    for e in result.events
                ],
            }

        async with get_db() as session:
            repo = ConversationRepository(session)
            assistant_msg = await repo.add_message(
                session_id=_get_session_id(),
                role="assistant",
                message_type="chat",
                content=result.response,
                tool_calls=tool_calls_data,
                metadata=result.usage,
            )
            assistant_msg_id = str(assistant_msg.id)

        return ChatResponse(status="ok", message_id=assistant_msg_id)


@router.get("/chat/history", response_model=HistoryResponse)
async def chat_history():
    """Return the last 100 conversation messages."""
    async with get_db() as session:
        repo = ConversationRepository(session)
        db_messages = await repo.get_session_messages(
            session_id=_get_session_id(), limit=100,
        )

    messages = [
        HistoryMessage(
            id=str(msg.id),
            role=msg.role,
            content=msg.content,
            message_type=msg.message_type,
            tool_calls=msg.tool_calls,
            created_at=msg.created_at.isoformat() if msg.created_at else "",
        )
        for msg in db_messages
    ]

    return HistoryResponse(messages=messages)
