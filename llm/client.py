"""Communicate with Groq without owning browser or action logic."""

import os
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from time import perf_counter
from typing import Any

from dotenv import load_dotenv
from groq import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    Groq,
    GroqError,
    RateLimitError,
)


class LLMConfigurationError(ValueError):
    """Raised when required environment configuration is missing."""


class LLMRequestError(Exception):
    """A safe, categorized Groq request failure."""

    def __init__(
        self,
        error_type: str,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        diagnostic: str | None = None,
        retry_after_seconds: float | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.status_code = status_code
        self.code = code
        self.diagnostic = diagnostic or message
        self.retry_after_seconds = retry_after_seconds
        self.retryable = retryable


@dataclass(frozen=True)
class LLMResponse:
    """Model output plus usage and latency recorded by the client."""

    content: str | None
    tool_calls: tuple[Any, ...]
    usage: dict[str, int]
    latency_ms: float
    usage_reported: bool = True


class LLMClient:
    """Send system/user messages to Groq and return raw model output."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 30.0,
        groq_client: Any | None = None,
        http_client: Any | None = None,
        reasoning_effort: str = "low",
        max_completion_tokens: int = 1024,
        response_format: dict[str, Any] | None = None,
    ) -> None:
        """Load environment values and configure a Groq client with no retries."""
        load_dotenv()
        self.model = model or os.getenv("GROQ_MODEL")
        self.reasoning_effort = reasoning_effort
        self.max_completion_tokens = max_completion_tokens
        self.response_format = response_format
        if not self.model:
            raise LLMConfigurationError(
                "GROQ_MODEL is required. Set it in the environment or .env."
            )

        if groq_client is not None:
            self._client = groq_client
            return

        resolved_api_key = api_key or os.getenv("GROQ_API_KEY")
        if not resolved_api_key:
            raise LLMConfigurationError(
                "GROQ_API_KEY is required. Set it in the environment or .env."
            )

        options = {"api_key": resolved_api_key, "timeout": timeout_seconds, "max_retries": 0}
        if http_client is not None:
            options["http_client"] = http_client
        self._client = Groq(**options)

    def close(self) -> None:
        """Release this client's HTTP transport when a request-owned run finishes."""
        self._client.close()

    def chat(
        self,
        system_message: str | None = None,
        user_message: str | None = None,
        *,
        tools: list[dict[str, Any]] | None = None,
        messages: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        """Send a conversation and return model output metadata."""
        if messages is None:
            if system_message is None or user_message is None:
                raise TypeError(
                    "system_message and user_message are required without messages."
                )
            request_messages = [
                {"role": "system", "content": system_message},
                {"role": "user", "content": user_message},
            ]
        else:
            request_messages = list(messages)

        request: dict[str, Any] = {
            "model": self.model,
            "messages": request_messages,
            "temperature": 0,
            "max_completion_tokens": self.max_completion_tokens,
            "reasoning_effort": self.reasoning_effort,
        }
        if tools:
            request["tools"] = tools
            request["tool_choice"] = "auto"
        if self.response_format is not None:
            request["response_format"] = self.response_format

        started_at = perf_counter()
        try:
            response = self._client.chat.completions.create(**request)
        except AuthenticationError as error:
            raise _request_error(error, "authentication_failure") from None
        except RateLimitError as error:
            raise _request_error(error, "rate_limit") from None
        except APITimeoutError as error:
            raise _request_error(error, "request_timeout") from None
        except APIConnectionError as error:
            raise _request_error(error, "connection_failure") from None
        except GroqError as error:
            raise _request_error(error, "api_failure") from None
        latency_ms = (perf_counter() - started_at) * 1000

        message = response.choices[0].message
        usage = getattr(response, "usage", None)
        return LLMResponse(
            content=getattr(message, "content", None),
            tool_calls=tuple(getattr(message, "tool_calls", None) or ()),
            usage={
                "prompt_tokens": getattr(usage, "prompt_tokens", 0),
                "completion_tokens": getattr(usage, "completion_tokens", 0),
                "total_tokens": getattr(usage, "total_tokens", 0),
            },
            latency_ms=latency_ms,
            usage_reported=usage is not None,
        )


def _request_error(error: Exception, fallback_type: str) -> LLMRequestError:
    """Convert a Groq exception without exposing credentials or raw bodies."""
    status_code = getattr(error, "status_code", None)
    body = getattr(error, "body", None)
    error_body = body.get("error", {}) if isinstance(body, dict) else {}
    code = (
        error_body.get("code")
        if isinstance(error_body, dict)
        else None
    )

    error_type = fallback_type
    retryable = False
    if code == "tool_use_failed":
        error_type = "tool_use_failed"
    elif status_code == 401:
        error_type = "authentication_failure"
    elif status_code == 429:
        error_type = "rate_limit"
        retryable = True
    elif status_code is not None and status_code >= 500:
        error_type = "server_error"
        retryable = True
    elif fallback_type == "request_timeout":
        retryable = True
    elif fallback_type == "connection_failure":
        retryable = True

    message = {
        "tool_use_failed": "Groq rejected tool use because the model did not call a tool.",
        "authentication_failure": "Groq authentication failed. Check GROQ_API_KEY.",
        "rate_limit": "Groq rate limit reached. Retry later.",
        "request_timeout": "The Groq request timed out.",
        "connection_failure": "The Groq API could not be reached.",
        "server_error": "The Groq server returned an error.",
        "api_failure": "The Groq API returned an error.",
    }[error_type]

    return LLMRequestError(
        error_type,
        message,
        status_code=status_code,
        code=code if code == "tool_use_failed" else None,
        diagnostic=message,
        retry_after_seconds=_retry_after_seconds(error),
        retryable=retryable,
    )


def _retry_after_seconds(error: Exception) -> float | None:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None

    retry_after_ms = headers.get("retry-after-ms")
    if retry_after_ms is not None:
        try:
            return float(retry_after_ms) / 1000
        except (TypeError, ValueError):
            pass

    retry_after = headers.get("retry-after")
    if retry_after is not None:
        try:
            parsed_seconds = float(retry_after)
            return max(0.0, parsed_seconds)
        except (TypeError, ValueError):
            try:
                retry_date = parsedate_to_datetime(retry_after)
                if retry_date is not None:
                    from datetime import datetime, timezone

                    return max(
                        0.0,
                        (retry_date - datetime.now(timezone.utc)).total_seconds(),
                    )
            except (TypeError, ValueError):
                pass
    return None
