"""Abstract interface for pluggable LLM providers (non-streaming & SSE streaming)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional

from codingagent.types import LLMResponse, Message

StreamCallback = Callable[[str], None]


class LLMProviderError(RuntimeError):
    """Raised when an LLM API call fails unrecoverably."""


class BaseLLMProvider(ABC):
    """Contract implemented by all CodingAgent LLM adapters."""

    def __init__(self, model: str) -> None:
        self.model = model

    @abstractmethod
    def chat(
        self,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        """Send a normalized conversation + tool schema list and return an LLMResponse."""

    def chat_stream(
        self,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        on_delta: Optional[StreamCallback] = None,
    ) -> LLMResponse:
        """Stream assistant text chunks via `on_delta` and return the final assembled LLMResponse.

        Providers may override this for true SSE streaming; default falls back to `chat()`.
        """
        resp = self.chat(messages=messages, tools=tools, temperature=temperature)
        if resp.content and on_delta is not None:
            on_delta(resp.content)
        return resp
