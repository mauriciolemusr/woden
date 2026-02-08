"""
Woden v2 — Chat API Router

POST /api/chat    — Send a message to Woden, triggers agent loop
GET  /api/chat/history — Retrieve conversation history
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.ai.agent import AgentEvent, run_agent
from backend.ai.context_builder import build_agent_context, load_memory_files
from backend.ai.tools import ALL_TOOL_SCHEMAS, TOOL_EXECUTORS
from backend.db.connection import get_db
from backend.db.repositories.conversation_repo import ConversationRepository

logger = logging.getLogger("woden")

router = APIRouter()

# Single-user: one session, one lock
_session_id = uuid.uuid4()
_agent_lock = asyncio.Lock()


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

    Only includes user/assistant chat messages — tool_call and tool_result
    rows are stored for the UI but don't need to be replayed into the
    agent's conversation_history because the agent builds those internally
    during its own loop.
    """
    history: list[dict] = []
    for msg in db_messages:
        if msg.role not in ("user", "assistant"):
            continue
        if msg.message_type != "chat":
            continue
        if not msg.content:
            continue
        history.append({"role": msg.role, "content": msg.content})
    return history


async def _build_context() -> dict:
    """Build the context dict for run_agent from live data sources."""
    context: dict = {}

    # Memory files (always available, filesystem-based)
    context["memory_files"] = load_memory_files()

    # Positions, account, market state — best-effort from broker
    try:
        from backend.main import app_state

        if app_state.broker_client:
            try:
                account = await app_state.broker_client.get_account_balance()
                context["account"] = account
            except Exception:
                pass
            try:
                positions = await app_state.broker_client.get_positions()
                context["positions"] = positions
            except Exception:
                pass

        if app_state.quote_provider:
            try:
                market_state = await app_state.quote_provider.get_market_status()
                context["market_state"] = market_state
            except Exception:
                pass
    except ImportError:
        pass

    return context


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
                session_id=_session_id,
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

        # 2. Load conversation history (last 50 chat messages)
        async with get_db() as session:
            repo = ConversationRepository(session)
            db_messages = await repo.get_recent_messages(
                session_id=_session_id, limit=50,
            )
        conversation_history = _db_messages_to_conversation_history(db_messages)

        # 3. Build context
        context = await _build_context()

        # 4. Set up event callback → WebSocket streaming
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

        # 5. Run the agent
        try:
            result = await run_agent(
                user_message=req.message,
                conversation_history=conversation_history,
                context=context,
                tools=ALL_TOOL_SCHEMAS,
                tool_executors=TOOL_EXECUTORS,
                on_event=on_event,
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
                session_id=_session_id,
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
            session_id=_session_id, limit=100,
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
