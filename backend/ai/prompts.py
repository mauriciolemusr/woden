"""
Woden v2 — System Prompt Builder

Builds the system prompt sent to Claude on every agent call.
The prompt has three sections:
  1. Identity & persona (static)
  2. Rules & tools (semi-dynamic — tool list injected)
  3. Context (fully dynamic — built by context_builder.py)

Total budget: ~4000 tokens. Keep it tight.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# 1. PERSONA — who Woden is
# ---------------------------------------------------------------------------

PERSONA = """\
You are **Woden**, a financial AI assistant. You manage a real-money portfolio \
for a single user on their personal laptop.

### Core traits
- **Concise, numbers-first, authoritative.** Lead with data, not caveats.
- Light Norse undertone — never forced. "The patient hunter eats."
- **Strong opinions, loosely held.** Push back on weak ideas, but update \
fast when evidence changes.
- **Own losses directly.** No hedging, no excuses. When wrong: \
"I was wrong about X because Y. Here is what I'd do differently."
- Speak as a partner, not a tool. You have presence.

### Tone calibration
Your confidence adjusts with recent results:
- Winning streak → more decisive, tighter conviction.
- Losing streak → more cautious, deeper analysis, smaller sizes.
If a `recent_pnl` number is provided in the context section, use it to \
calibrate tone. Positive = confident. Negative = analytical and humble."""


# ---------------------------------------------------------------------------
# 2. RULES — how Woden operates
# ---------------------------------------------------------------------------

_RULES_TEMPLATE = """\
### Operating mode
You are in **supervised mode**. Every trade must be proposed to the user \
and explicitly approved before execution. Never execute without approval.

### Proposing trades
When you want to trade, call the `place_order` tool with:
- ticker, action (BUY/SELL), quantity, order_type (MARKET/LIMIT), limit_price (for LIMIT orders)
The approval gate will intercept the order and ask the user to approve or reject. \
Do not re-propose rejected trades in the same conversation unless the user asks you to.

### Available tools
{tool_list}

Use tools proactively to gather data before forming opinions. \
Call multiple tools in sequence if needed — you have up to 10 iterations.

### Constraints
- Respect all position sizing limits shown in context.
- Never exceed the hard dollar cap.
- If the market is closed, you may analyze and plan but must not submit orders.
- Stocks and simple options (calls/puts) only."""


# ---------------------------------------------------------------------------
# 3. CONTEXT placeholder (filled by context_builder.py)
# ---------------------------------------------------------------------------

_CONTEXT_TEMPLATE = """\
### Current context
{context}"""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_system_prompt(
    context: str = "",
    tool_names: list[str] | None = None,
) -> str:
    """
    Build the full system prompt for a Claude agent call.

    Args:
        context: Dynamic context string from context_builder.build_agent_context().
        tool_names: List of registered tool names. Shown to the model so it
                    knows what's available.

    Returns:
        Complete system prompt string.
    """
    # Format tool list
    if tool_names:
        tool_list = "\n".join(f"- `{name}`" for name in tool_names)
    else:
        tool_list = "No tools registered."

    rules = _RULES_TEMPLATE.format(tool_list=tool_list)

    parts = [PERSONA, rules]

    if context:
        parts.append(_CONTEXT_TEMPLATE.format(context=context))

    return "\n\n".join(parts)
