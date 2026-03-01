"""
Woden Raven Network — Ollama Cloud Client

Async client for Qwen3.5-397B via Ollama Cloud's OpenAI-compatible endpoint.
Uses httpx directly (already a project dependency) — no additional packages needed.
"""

import asyncio
import logging
import os
from dataclasses import dataclass, field
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

OLLAMA_BASE = "https://ollama.com/v1"
RAVEN_MODEL = "qwen3.5:397b-cloud"
RAVEN_TIMEOUT = 120.0
RAVEN_MAX_RETRIES = 2
RAVEN_RETRY_DELAY = 2.0  # seconds, doubles on each retry


# ---------------------------------------------------------------------------
# Response types
# ---------------------------------------------------------------------------

@dataclass
class OllamaToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass
class OllamaResponse:
    content: str
    tool_calls: list[OllamaToolCall] = field(default_factory=list)
    finish_reason: str = "stop"
    model: str = RAVEN_MODEL


# ---------------------------------------------------------------------------
# Schema converter: Anthropic → OpenAI tool format
# ---------------------------------------------------------------------------

def anthropic_to_openai_tool(schema: dict[str, Any]) -> dict[str, Any]:
    """
    Convert an Anthropic tool schema to OpenAI function-calling format.

    Anthropic: {"name":..., "description":..., "input_schema":{...}}
    OpenAI:    {"type":"function","function":{"name":...,"description":...,"parameters":{...}}}
    """
    return {
        "type": "function",
        "function": {
            "name": schema["name"],
            "description": schema.get("description", ""),
            "parameters": schema.get("input_schema", {"type": "object", "properties": {}}),
        },
    }


def convert_tool_schemas(anthropic_schemas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert a list of Anthropic tool schemas to OpenAI format."""
    return [anthropic_to_openai_tool(s) for s in anthropic_schemas]


# ---------------------------------------------------------------------------
# Ollama Cloud client
# ---------------------------------------------------------------------------

class OllamaRavenClient:
    """
    Async client for Ollama Cloud (OpenAI-compatible endpoint).

    Handles authentication, retries, and response parsing for Raven agents.
    """

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or os.getenv("OLLAMA_API_KEY", "")
        if not self._api_key:
            logger.warning("OLLAMA_API_KEY not set — Raven calls will fail")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.2,
    ) -> OllamaResponse:
        """
        Send a chat completion request to Ollama Cloud.

        Args:
            messages: OpenAI-format message list.
            tools: Optional list of OpenAI-format tool schemas.
            max_tokens: Maximum tokens in response.
            temperature: Sampling temperature (lower = more focused).

        Returns:
            OllamaResponse with content and any tool calls.
        """
        payload: dict[str, Any] = {
            "model": RAVEN_MODEL,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        last_error: Exception | None = None

        for attempt in range(RAVEN_MAX_RETRIES + 1):
            try:
                async with httpx.AsyncClient(timeout=RAVEN_TIMEOUT) as client:
                    resp = await client.post(
                        f"{OLLAMA_BASE}/chat/completions",
                        headers=self._headers(),
                        json=payload,
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    return self._parse_response(data)

            except httpx.HTTPStatusError as e:
                status = e.response.status_code
                if status == 401:
                    raise RuntimeError(
                        "Ollama Cloud auth failed — check OLLAMA_API_KEY"
                    ) from e
                if status == 429:
                    # Rate limited — wait longer
                    wait = RAVEN_RETRY_DELAY * (2 ** attempt) + 5
                    logger.warning(f"Raven rate limited (429), waiting {wait}s")
                    await asyncio.sleep(wait)
                    last_error = e
                    continue
                last_error = e
                if attempt < RAVEN_MAX_RETRIES:
                    wait = RAVEN_RETRY_DELAY * (2 ** attempt)
                    logger.debug(f"Raven HTTP error {status}, retry {attempt+1} in {wait}s")
                    await asyncio.sleep(wait)
                    continue
                raise

            except (httpx.TimeoutException, httpx.ConnectError) as e:
                last_error = e
                if attempt < RAVEN_MAX_RETRIES:
                    wait = RAVEN_RETRY_DELAY * (2 ** attempt)
                    logger.debug(f"Raven connection error, retry {attempt+1} in {wait}s: {e}")
                    await asyncio.sleep(wait)
                    continue
                raise RuntimeError(
                    f"Raven Ollama connection failed after {RAVEN_MAX_RETRIES+1} attempts: {e}"
                ) from e

        raise RuntimeError(f"Raven chat failed after retries: {last_error}")

    def _parse_response(self, data: dict[str, Any]) -> OllamaResponse:
        """Parse an OpenAI-compatible chat completion response."""
        choices = data.get("choices", [])
        if not choices:
            return OllamaResponse(content="", finish_reason="stop")

        choice = choices[0]
        message = choice.get("message", {})
        finish_reason = choice.get("finish_reason", "stop")

        content = message.get("content") or ""

        # Parse tool calls
        tool_calls: list[OllamaToolCall] = []
        raw_tool_calls = message.get("tool_calls") or []
        for tc in raw_tool_calls:
            try:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                # Arguments may be a string (JSON) or already a dict
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    import json
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                if name:
                    tool_calls.append(OllamaToolCall(name=name, arguments=args))
            except Exception as e:
                logger.debug(f"Failed to parse tool call: {e}")

        return OllamaResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            model=data.get("model", RAVEN_MODEL),
        )


# ---------------------------------------------------------------------------
# Singleton helper
# ---------------------------------------------------------------------------

_client: OllamaRavenClient | None = None


def get_raven_client() -> OllamaRavenClient:
    """Get or create the singleton Raven client."""
    global _client
    if _client is None:
        _client = OllamaRavenClient()
    return _client
