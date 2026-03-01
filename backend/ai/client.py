"""
Woden Trading Assistant - Claude AI Client

This module provides a robust Claude API client with:
- Exponential backoff retry logic
- Rate limiting
- Error handling
- Response caching (optional)
"""

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any

import anthropic
from anthropic import APIConnectionError, APIStatusError, RateLimitError

logger = logging.getLogger(__name__)


# Default model for cost-effective analysis
DEFAULT_MODEL = "claude-sonnet-4-6"
MAX_TOKENS_DEFAULT = 16000


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_retries: int = 3
    initial_delay: float = 1.0
    max_delay: float = 60.0
    exponential_base: float = 2.0
    jitter: bool = True


@dataclass
class ToolCall:
    """A tool_use block from Claude's response."""
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class ClaudeResponse:
    """Structured response from Claude API."""
    content: str
    model: str
    input_tokens: int
    output_tokens: int
    stop_reason: str
    latency_ms: float
    tool_calls: list[ToolCall] = field(default_factory=list)
    thinking: str | None = None  # Extended thinking content, if enabled
    thinking_blocks: list[dict] = field(default_factory=list)  # Raw blocks with signatures for round-tripping

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0


class ClaudeClientError(Exception):
    """Base exception for Claude client errors."""
    pass


class ClaudeRateLimitError(ClaudeClientError):
    """Rate limit exceeded after all retries."""
    pass


class ClaudeContextOverflowError(ClaudeClientError):
    """Context window exceeded — messages too large for the model."""
    pass


class ClaudeAPIError(ClaudeClientError):
    """API error from Claude."""
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class ClaudeOverloadedError(ClaudeClientError):
    """API is overloaded (529) — temporary service unavailability."""
    pass


class ClaudeClient:
    """
    Async Claude API client with retry and rate limiting.

    Usage:
        client = ClaudeClient()
        response = await client.complete(
            system_prompt="You are a trading analyst.",
            user_message="Analyze AAPL stock."
        )
        print(response.content)
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_MODEL,
        max_tokens: int = MAX_TOKENS_DEFAULT,
        retry_config: RetryConfig | None = None,
        timeout: float = 120.0,
    ):
        """
        Initialize the Claude client.

        Args:
            api_key: Anthropic API key. If None, uses ANTHROPIC_API_KEY env var.
            model: Model to use for completions.
            max_tokens: Maximum tokens in response.
            retry_config: Configuration for retry behavior.
            timeout: Request timeout in seconds.
        """
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ClaudeClientError(
                "API key required. Set ANTHROPIC_API_KEY environment variable "
                "or pass api_key parameter."
            )

        self.model = model
        self.max_tokens = max_tokens
        self.retry_config = retry_config or RetryConfig()
        self.timeout = timeout

        # Initialize async client
        self._client = anthropic.AsyncAnthropic(
            api_key=self.api_key,
            timeout=self.timeout,
            default_headers={"anthropic-beta": "context-1m-2025-08-07"},
        )

        # Request tracking for rate limiting
        self._last_request_time: float = 0
        self._min_request_interval: float = 0.5  # Minimum 500ms between requests

        logger.info(f"Claude client initialized with model: {self.model}")

    async def _wait_for_rate_limit(self) -> None:
        """Ensure minimum interval between requests."""
        now = time.monotonic()
        elapsed = now - self._last_request_time
        if elapsed < self._min_request_interval:
            await asyncio.sleep(self._min_request_interval - elapsed)
        self._last_request_time = time.monotonic()

    def _calculate_delay(self, attempt: int) -> float:
        """Calculate delay for retry with exponential backoff and jitter."""
        delay = self.retry_config.initial_delay * (
            self.retry_config.exponential_base ** attempt
        )
        delay = min(delay, self.retry_config.max_delay)

        if self.retry_config.jitter:
            # Add random jitter of +/- 25%
            import random
            jitter = delay * 0.25 * (2 * random.random() - 1)
            delay += jitter

        return max(0.1, delay)  # Minimum 100ms delay

    def _parse_response(self, response: Any, latency_ms: float) -> ClaudeResponse:
        """Parse an API response into a ClaudeResponse, extracting text, tool_use, and thinking blocks."""
        content = ""
        tool_calls: list[ToolCall] = []
        thinking_parts: list[str] = []
        thinking_blocks: list[dict] = []

        for block in response.content:
            if block.type == "text":
                content += block.text
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id,
                    name=block.name,
                    input=block.input,
                ))
            elif block.type == "thinking":
                thinking_parts.append(block.thinking)
                # Capture raw block with signature — required for round-tripping in tool loops
                thinking_blocks.append({
                    "type": "thinking",
                    "thinking": block.thinking,
                    "signature": block.signature,
                })
            elif block.type == "redacted_thinking":
                # Must also be passed back unmodified
                thinking_blocks.append({
                    "type": "redacted_thinking",
                    "data": block.data,
                })

        return ClaudeResponse(
            content=content,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            stop_reason=response.stop_reason or "unknown",
            latency_ms=latency_ms,
            tool_calls=tool_calls,
            thinking="\n".join(thinking_parts) if thinking_parts else None,
            thinking_blocks=thinking_blocks,
        )

    async def complete(
        self,
        system_prompt: str,
        user_message: str,
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.7,
        stop_sequences: list[str] | None = None,
        tools: list[dict] | None = None,
        thinking: dict | None = None,
    ) -> ClaudeResponse:
        """
        Send a completion request to Claude with retry logic.

        Args:
            system_prompt: System instructions for Claude.
            user_message: User message to complete.
            model: Override default model.
            max_tokens: Override default max tokens.
            temperature: Sampling temperature (0-1).
            stop_sequences: Sequences that stop generation.
            tools: Tool definitions for Claude's tool_use feature.
            thinking: Extended thinking config (see send_messages).

        Returns:
            ClaudeResponse with the completion result.

        Raises:
            ClaudeRateLimitError: If rate limit exceeded after all retries.
            ClaudeAPIError: If API returns an error.
        """
        messages = [{"role": "user", "content": user_message}]
        return await self.send_messages(
            system_prompt=system_prompt,
            messages=messages,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            stop_sequences=stop_sequences,
            tools=tools,
            thinking=thinking,
        )

    async def send_messages(
        self,
        system_prompt: str | list[dict],
        messages: list[dict],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.7,
        stop_sequences: list[str] | None = None,
        tools: list[dict] | None = None,
        tool_choice: dict | None = None,
        thinking: dict | None = None,
    ) -> ClaudeResponse:
        """
        Send messages to Claude with retry logic. Core method for all API calls.

        Supports tool_use: when tools are provided, Claude may return tool_use
        content blocks. These are parsed into ClaudeResponse.tool_calls.

        Args:
            system_prompt: System instructions — either a single string or a list
                of pre-built system blocks (each with type/text/cache_control).
                When a list is provided, it's used directly as the system parameter,
                enabling split static/dynamic caching.
            messages: Conversation messages (role + content).
            model: Override default model.
            max_tokens: Override default max tokens.
            temperature: Sampling temperature (0-1).
            stop_sequences: Sequences that stop generation.
            tools: Tool definitions for Claude's tool_use feature.
            thinking: Extended thinking config, e.g.
                      {"type": "enabled", "budget_tokens": 10000}.
                      When enabled, temperature is removed (not allowed with thinking).

        Returns:
            ClaudeResponse with text content, any tool_calls, and optional thinking.
        """
        model = model or self.model
        max_tokens = max_tokens or self.max_tokens

        last_exception: Exception | None = None

        for attempt in range(self.retry_config.max_retries + 1):
            try:
                await self._wait_for_rate_limit()

                start_time = time.monotonic()

                # Build system blocks: accept pre-built list or wrap a string
                if isinstance(system_prompt, list):
                    system_blocks = system_prompt
                else:
                    system_blocks = [
                        {
                            "type": "text",
                            "text": system_prompt,
                            "cache_control": {"type": "ephemeral"},
                        }
                    ]

                kwargs: dict[str, Any] = {
                    "model": model,
                    "max_tokens": max_tokens,
                    "system": system_blocks,
                    "messages": messages,
                }
                # Extended thinking and temperature are mutually exclusive
                if thinking:
                    kwargs["thinking"] = thinking
                else:
                    kwargs["temperature"] = temperature
                if stop_sequences:
                    kwargs["stop_sequences"] = stop_sequences
                if tools:
                    # Cache tool definitions — last tool gets cache_control
                    tools_copy = [dict(t) for t in tools]
                    tools_copy[-1] = {
                        **tools_copy[-1],
                        "cache_control": {"type": "ephemeral"},
                    }
                    kwargs["tools"] = tools_copy
                    if tool_choice:
                        kwargs["tool_choice"] = tool_choice

                response = await self._client.messages.create(**kwargs)

                latency_ms = (time.monotonic() - start_time) * 1000
                result = self._parse_response(response, latency_ms)

                logger.debug(
                    f"Claude completion successful: {result.total_tokens} tokens, "
                    f"{len(result.tool_calls)} tool calls, "
                    f"{result.latency_ms:.0f}ms"
                )

                return result

            except RateLimitError as e:
                last_exception = e
                if attempt < self.retry_config.max_retries:
                    delay = self._calculate_delay(attempt)
                    logger.warning(
                        f"Rate limit hit, retrying in {delay:.1f}s "
                        f"(attempt {attempt + 1}/{self.retry_config.max_retries + 1})"
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.error("Rate limit exceeded after all retries")
                    raise ClaudeRateLimitError(
                        f"Rate limit exceeded after {self.retry_config.max_retries + 1} attempts"
                    ) from e

            except APIConnectionError as e:
                last_exception = e
                if attempt < self.retry_config.max_retries:
                    delay = self._calculate_delay(attempt)
                    logger.warning(
                        f"Connection error, retrying in {delay:.1f}s "
                        f"(attempt {attempt + 1}/{self.retry_config.max_retries + 1}): {e}"
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.error(f"Connection failed after all retries: {e}")
                    raise ClaudeAPIError(
                        f"Connection failed after {self.retry_config.max_retries + 1} attempts: {e}"
                    ) from e

            except APIStatusError as e:
                # Don't retry on 4xx errors (except 429 which is RateLimitError)
                if 400 <= e.status_code < 500:
                    # Detect context length overflow
                    err_msg = str(e.message).lower()
                    if "too long" in err_msg or "context length" in err_msg or "token" in err_msg and "limit" in err_msg:
                        logger.error(f"Context overflow: {e.message}")
                        raise ClaudeContextOverflowError(e.message) from e
                    logger.error(f"API error (no retry): {e.status_code} - {e.message}")
                    raise ClaudeAPIError(e.message, e.status_code) from e

                # 529 — service overloaded; retry with backoff then raise distinct error
                if e.status_code == 529:
                    last_exception = e
                    if attempt < self.retry_config.max_retries:
                        delay = self._calculate_delay(attempt)
                        logger.warning(
                            f"API overloaded (529), retrying in {delay:.1f}s "
                            f"(attempt {attempt + 1}/{self.retry_config.max_retries + 1})"
                        )
                        await asyncio.sleep(delay)
                        continue
                    else:
                        logger.error("API overloaded after all retries — service unavailable")
                        raise ClaudeOverloadedError(
                            f"API overloaded after {self.retry_config.max_retries + 1} attempts"
                        ) from e

                last_exception = e
                if attempt < self.retry_config.max_retries:
                    delay = self._calculate_delay(attempt)
                    logger.warning(
                        f"API error {e.status_code}, retrying in {delay:.1f}s "
                        f"(attempt {attempt + 1}/{self.retry_config.max_retries + 1})"
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.error(f"API error after all retries: {e.status_code} - {e.message}")
                    raise ClaudeAPIError(e.message, e.status_code) from e

        # Should not reach here, but just in case
        raise ClaudeAPIError(f"Unexpected retry exhaustion: {last_exception}")

    async def complete_with_conversation(
        self,
        system_prompt: str,
        messages: list[dict],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.7,
        tools: list[dict] | None = None,
    ) -> ClaudeResponse:
        """
        Send a multi-turn conversation to Claude.

        Delegates to send_messages with full retry logic.

        Args:
            system_prompt: System instructions.
            messages: List of {"role": "user"|"assistant", "content": ...}.
            model: Override default model.
            max_tokens: Override default max tokens.
            temperature: Sampling temperature.
            tools: Tool definitions for Claude's tool_use feature.

        Returns:
            ClaudeResponse with the completion result.
        """
        return await self.send_messages(
            system_prompt=system_prompt,
            messages=messages,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            tools=tools,
        )

    async def health_check(self) -> bool:
        """
        Quick health check to verify API connectivity.

        Returns:
            True if API is reachable and working.
        """
        try:
            response = await self.complete(
                system_prompt="You are a helpful assistant.",
                user_message="Respond with only the word 'OK'.",
                max_tokens=10,
                temperature=0,
            )
            return "OK" in response.content.upper()
        except ClaudeClientError:
            return False

    async def close(self) -> None:
        """Close the client and release resources."""
        await self._client.close()
        logger.info("Claude client closed")

    async def __aenter__(self) -> "ClaudeClient":
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.close()


# Convenience function for simple usage
async def get_claude_client() -> ClaudeClient:
    """
    Factory function to get a configured Claude client.

    Uses environment variables for configuration:
    - ANTHROPIC_API_KEY: Required API key
    - CLAUDE_MODEL: Optional model override
    - CLAUDE_MAX_TOKENS: Optional max tokens override
    """
    model = os.environ.get("CLAUDE_MODEL", DEFAULT_MODEL)
    max_tokens = int(os.environ.get("CLAUDE_MAX_TOKENS", MAX_TOKENS_DEFAULT))

    return ClaudeClient(model=model, max_tokens=max_tokens)
