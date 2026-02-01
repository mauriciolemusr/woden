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
from dataclasses import dataclass
from functools import wraps
from typing import Any

import anthropic
from anthropic import APIConnectionError, APIStatusError, RateLimitError

logger = logging.getLogger(__name__)


# Default model for cost-effective analysis
DEFAULT_MODEL = "claude-sonnet-4-20250514"
MAX_TOKENS_DEFAULT = 4096


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_retries: int = 3
    initial_delay: float = 1.0
    max_delay: float = 60.0
    exponential_base: float = 2.0
    jitter: bool = True


@dataclass
class ClaudeResponse:
    """Structured response from Claude API."""
    content: str
    model: str
    input_tokens: int
    output_tokens: int
    stop_reason: str
    latency_ms: float

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class ClaudeClientError(Exception):
    """Base exception for Claude client errors."""
    pass


class ClaudeRateLimitError(ClaudeClientError):
    """Rate limit exceeded after all retries."""
    pass


class ClaudeAPIError(ClaudeClientError):
    """API error from Claude."""
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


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

    async def complete(
        self,
        system_prompt: str,
        user_message: str,
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.7,
        stop_sequences: list[str] | None = None,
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

        Returns:
            ClaudeResponse with the completion result.

        Raises:
            ClaudeRateLimitError: If rate limit exceeded after all retries.
            ClaudeAPIError: If API returns an error.
        """
        model = model or self.model
        max_tokens = max_tokens or self.max_tokens

        last_exception: Exception | None = None

        for attempt in range(self.retry_config.max_retries + 1):
            try:
                await self._wait_for_rate_limit()

                start_time = time.monotonic()

                response = await self._client.messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    system=system_prompt,
                    messages=[{"role": "user", "content": user_message}],
                    temperature=temperature,
                    stop_sequences=stop_sequences or [],
                )

                latency_ms = (time.monotonic() - start_time) * 1000

                # Extract content from response
                content = ""
                for block in response.content:
                    if block.type == "text":
                        content += block.text

                result = ClaudeResponse(
                    content=content,
                    model=response.model,
                    input_tokens=response.usage.input_tokens,
                    output_tokens=response.usage.output_tokens,
                    stop_reason=response.stop_reason or "unknown",
                    latency_ms=latency_ms,
                )

                logger.debug(
                    f"Claude completion successful: {result.total_tokens} tokens, "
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
                    logger.error(f"API error (no retry): {e.status_code} - {e.message}")
                    raise ClaudeAPIError(e.message, e.status_code) from e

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
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.7,
    ) -> ClaudeResponse:
        """
        Send a multi-turn conversation to Claude.

        Args:
            system_prompt: System instructions.
            messages: List of {"role": "user"|"assistant", "content": str}.
            model: Override default model.
            max_tokens: Override default max tokens.
            temperature: Sampling temperature.

        Returns:
            ClaudeResponse with the completion result.
        """
        model = model or self.model
        max_tokens = max_tokens or self.max_tokens

        await self._wait_for_rate_limit()

        start_time = time.monotonic()

        try:
            response = await self._client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system_prompt,
                messages=messages,
                temperature=temperature,
            )

            latency_ms = (time.monotonic() - start_time) * 1000

            content = ""
            for block in response.content:
                if block.type == "text":
                    content += block.text

            return ClaudeResponse(
                content=content,
                model=response.model,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                stop_reason=response.stop_reason or "unknown",
                latency_ms=latency_ms,
            )

        except (RateLimitError, APIConnectionError, APIStatusError) as e:
            logger.error(f"Conversation completion failed: {e}")
            raise ClaudeAPIError(str(e)) from e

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
