"""
Woden v2 — Token Budget Management

Heuristic token estimation and message windowing for context window management.
No API calls needed — uses a conservative chars-per-token ratio.
"""

MODEL_CONTEXT_LIMIT = 200_000
MAX_OUTPUT_TOKENS = 4_096
SYSTEM_PROMPT_BUDGET = 5_000   # persona + rules + context
TOOL_SCHEMA_BUDGET = 7_000     # tool definitions (~51 tools × ~120-150 tokens each)
SAFETY_MARGIN = 10_000         # breathing room for mid-loop growth
CONVERSATION_BUDGET = (
    MODEL_CONTEXT_LIMIT
    - MAX_OUTPUT_TOKENS
    - SYSTEM_PROMPT_BUDGET
    - TOOL_SCHEMA_BUDGET
    - SAFETY_MARGIN
)  # ~178,000 tokens

# Conservative heuristic — slightly overestimates, which is safe
CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    """Estimate token count from a string using chars-per-token heuristic."""
    if not text:
        return 0
    return len(text) // CHARS_PER_TOKEN + 1


def estimate_message_tokens(message: dict) -> int:
    """
    Estimate token count for a single Claude API message.

    Handles both simple string content and list-of-blocks content
    (text, tool_use, tool_result).
    """
    content = message.get("content", "")
    if isinstance(content, str):
        return estimate_tokens(content) + 4  # role + framing overhead

    # List content: text blocks, tool_use blocks, tool_result blocks
    total = 4  # role + framing overhead
    for block in content:
        if isinstance(block, dict):
            block_type = block.get("type", "")
            if block_type == "text":
                total += estimate_tokens(block.get("text", ""))
            elif block_type == "tool_use":
                total += estimate_tokens(block.get("name", ""))
                # Tool input is a dict — estimate from its JSON repr
                import json
                try:
                    total += estimate_tokens(json.dumps(block.get("input", {})))
                except (TypeError, ValueError):
                    total += 50
            elif block_type == "tool_result":
                total += estimate_tokens(block.get("content", ""))
            else:
                # Unknown block type — estimate from string repr
                total += estimate_tokens(str(block))
        elif isinstance(block, str):
            total += estimate_tokens(block)

    return total


def select_messages_within_budget(
    messages: list[dict],
    budget: int = CONVERSATION_BUDGET,
) -> tuple[list[dict], list[dict], int]:
    """
    Select messages that fit within the token budget.

    Fills from newest to oldest — keeps the most recent conversation
    while dropping older messages that exceed the budget.

    Args:
        messages: Full conversation history (oldest first).
        budget: Token budget for conversation messages.

    Returns:
        (selected_messages, dropped_messages, tokens_used)
        - selected_messages: Messages that fit, in original order (oldest first)
        - dropped_messages: Messages that were cut, in original order
        - tokens_used: Estimated tokens in the selected messages
    """
    if not messages:
        return [], [], 0

    # Walk backwards (newest first), accumulating until budget is spent
    tokens_used = 0
    cutoff_index = 0  # everything before this index gets dropped

    for i in range(len(messages) - 1, -1, -1):
        msg_tokens = estimate_message_tokens(messages[i])
        if tokens_used + msg_tokens > budget:
            cutoff_index = i + 1
            break
        tokens_used += msg_tokens

    selected = messages[cutoff_index:]
    dropped = messages[:cutoff_index]

    return selected, dropped, tokens_used
