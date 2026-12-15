"""
Trade Confirmation Handler

Routes incoming Telegram confirmation replies back to the ApprovalGate.
Handles parsing, autocorrect, proposal matching, and approval routing.
"""

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# Common autocorrect mappings for phone keyboards
AUTOCORRECT_MAP: dict[str, str] = {
    "ues": "yes",
    "tes": "yes",
    "yea": "yes",
    "yew": "yes",
    "yee": "yes",
    "yer": "yes",
    "ye": "yes",
    "ya": "yes",
    "mo": "no",
    "ni": "no",
    "np": "no",
    "bo": "no",
}

# Approve patterns
_APPROVE_PATTERNS = re.compile(
    r"^(yes|y|confirm|do it|go|execute|approved?|ok|okay|yep|yup|affirmative|proceed)[\s,!.]*$",
    re.IGNORECASE,
)

# Reject patterns
_REJECT_PATTERNS = re.compile(
    r"^(no|n|reject|cancel|stop|don'?t|nope|negative|abort|decline)[\s,!.]*$",
    re.IGNORECASE,
)

# Proposal number prefix: "2y", "1 yes", "3n"
_PREFIX_PATTERN = re.compile(
    r"^(\d+)\s*([ynYN]|yes|no|approve|reject)\s*$", re.IGNORECASE
)


def parse_confirmation_reply(content: str) -> dict[str, Any]:
    """
    Parse a confirmation reply into a structured response.

    Returns:
        {
            "is_confirmation": bool,
            "approved": bool,
            "proposal_number": int | None,  # From prefix like "2y"
        }
    """
    raw = content.strip()
    text = raw.lower()

    # Check for proposal number prefix (e.g., "2y", "1 yes")
    proposal_number: int | None = None
    prefix_match = _PREFIX_PATTERN.match(text)
    if prefix_match:
        proposal_number = int(prefix_match.group(1))
        text = prefix_match.group(2).lower()

    # Apply autocorrect
    text = AUTOCORRECT_MAP.get(text, text)

    # Check approve
    if _APPROVE_PATTERNS.match(text):
        return {
            "is_confirmation": True,
            "approved": True,
            "proposal_number": proposal_number,
        }

    # Check reject
    if _REJECT_PATTERNS.match(text):
        return {
            "is_confirmation": True,
            "approved": False,
            "proposal_number": proposal_number,
        }

    return {"is_confirmation": False, "approved": False, "proposal_number": None}


async def handle_telegram_chat(content: str, chat_id: str = "") -> None:
    """Route a Telegram message through the agent and reply."""
    # Skip if it looks like a confirmation (gateway already handles those
    # via confirmation.response, but guard against duplicates)
    parsed = parse_confirmation_reply(content)
    if parsed["is_confirmation"]:
        return

    from backend.api.chat_router import chat, ChatRequest
    from fastapi import HTTPException

    # Tag so Woden knows it's from Telegram
    tagged = f"[Telegram] {content}"

    try:
        response = await chat(ChatRequest(message=tagged))
    except HTTPException as e:
        if e.status_code == 429:
            await _tg_reply("I'm working on something right now. Give me a moment.", chat_id=chat_id)
        else:
            logger.error(f"Telegram chat failed: {e.detail}")
        return
    except Exception as e:
        logger.error(f"Telegram chat error: {e}")
        return

    # Fetch the agent's response and relay to Telegram
    try:
        import uuid

        from backend.db.connection import get_db
        from backend.db.repositories.conversation_repo import ConversationRepository

        async with get_db() as session:
            repo = ConversationRepository(session)
            msg = await repo.get_by_id(uuid.UUID(response.message_id))
            if msg and msg.content:
                await _tg_reply(msg.content, chat_id=chat_id)
    except Exception as e:
        logger.error(f"Failed to relay response to Telegram: {e}")


async def _tg_reply(text: str, chat_id: str = "") -> None:
    """Send a message to Telegram using the existing outbound tool."""
    from backend.ai.tools.messaging import execute_send_telegram

    result = await execute_send_telegram({"message": text}, chat_id=chat_id)
    if "error" in result:
        logger.error(f"Telegram reply failed: {result['error']}")


class ConfirmationRouter:
    """
    Routes Telegram confirmation replies to the ApprovalGate.

    Wired into the MessageRouter as a message callback. When a Telegram
    message arrives that looks like a trade confirmation (y/n), this
    handler matches it to a pending proposal and calls approve/reject.
    """

    def __init__(self, approval_gate: Any) -> None:
        self._gate = approval_gate

    async def handle_inbound(self, message: Any) -> bool:
        """
        Process an inbound message. If it's a confirmation,
        route it to the approval gate (trade) or custom job store (schedule).

        Returns True if the message was handled as a confirmation.
        """
        from .router import Platform

        if message.platform != Platform.TELEGRAM:
            return False

        parsed = parse_confirmation_reply(message.content)
        if not parsed["is_confirmation"]:
            return False

        source = message.platform.value  # "telegram"

        # --- 1. Try trade approval first (existing behavior) ---
        proposal_id = self._match_proposal(parsed["proposal_number"])
        if proposal_id:
            if parsed["approved"]:
                success = await self._gate.approve(proposal_id, source=source)
                logger.info(
                    f"{source}: approved trade proposal {proposal_id[:8]} "
                    f"(success={success})"
                )
            else:
                success = await self._gate.reject(
                    proposal_id,
                    reason=f"Rejected via {source}",
                    source=source,
                )
                logger.info(
                    f"{source}: rejected trade proposal {proposal_id[:8]} "
                    f"(success={success})"
                )
            return True

        # --- 2. Try schedule approval ---
        try:
            from backend.heartbeat.custom_jobs import get_custom_job_store
            from backend.heartbeat.scheduler import get_heartbeat_scheduler

            store = get_custom_job_store()
            pending_schedules = store.list_pending()
            if pending_schedules:
                # Most recent pending schedule (last in list, since list_pending is oldest-first)
                target_job = pending_schedules[-1]
                scheduler = get_heartbeat_scheduler()

                if parsed["approved"]:
                    job = store.approve(target_job.id)
                    if job and scheduler:
                        scheduler.add_custom_job(job)
                    logger.info(f"{source}: approved schedule {target_job.id[:8]}")
                else:
                    store.reject(target_job.id)
                    logger.info(f"{source}: rejected schedule {target_job.id[:8]}")

                # Broadcast resolution
                try:
                    from backend.main import app_state
                    import asyncio
                    ws = app_state.websocket_manager
                    if ws:
                        status = "approved" if parsed["approved"] else "rejected"
                        asyncio.create_task(ws.broadcast_event("schedule_resolved", {
                            "job_id": target_job.id,
                            "status": status,
                            "source": source,
                        }))
                except Exception as e:
                    logger.debug(f"schedule_resolved broadcast failed: {e}")

                return True
        except Exception as e:
            logger.debug(f"Schedule approval check failed (non-critical): {e}")

        # --- 3. No match ---
        pending_trades = self._gate.get_pending_proposals()
        if parsed["proposal_number"] is not None and pending_trades:
            logger.warning(
                f"Proposal number {parsed['proposal_number']} not found "
                f"({len(pending_trades)} pending)"
            )
        else:
            logger.warning("Confirmation received but no pending trade or schedule proposals")

        return False

    def _match_proposal(self, proposal_number: int | None) -> str | None:
        """
        Match a reply to a pending proposal.

        - If proposal_number is given, match by ordering (1 = oldest pending).
        - If None, match the most recent pending proposal (single-pending model).
        """
        pending = self._gate.get_pending_proposals()
        if not pending:
            return None

        if proposal_number is not None:
            # 1-indexed: proposal_number=1 → first (oldest) pending
            idx = proposal_number - 1
            if 0 <= idx < len(pending):
                return pending[idx]["proposal_id"]
            # Fall back to most recent if number is out of range
            logger.warning(
                f"Proposal number {proposal_number} out of range "
                f"({len(pending)} pending), using most recent"
            )

        # Default: most recent pending proposal
        return pending[-1]["proposal_id"]
