"""Factory helpers for constructing LLM providers from AgentConfig."""

from __future__ import annotations

from codingagent.config import AgentConfig
from codingagent.providers.anthropic import AnthropicProvider
from codingagent.providers.base import BaseLLMProvider, LLMProviderError, StreamCallback
from codingagent.providers.mock import MockProvider
from codingagent.providers.openai_compat import OpenAICompatibleProvider, iter_sse_events


def create_provider(config: AgentConfig) -> BaseLLMProvider:
    """Instantiate the appropriate LLM adapter based on `config.provider`."""
    provider = config.provider.lower()
    if provider == "mock":
        return MockProvider(model=config.model)
    if provider == "anthropic":
        return AnthropicProvider(
            model=config.model,
            api_key=config.api_key,
            base_url=config.base_url,
        )
    # Default: OpenAI-compatible protocol (OpenAI, DeepSeek, Qwen, OpenRouter, Ollama, vLLM)
    return OpenAICompatibleProvider(
        model=config.model,
        api_key=config.api_key,
        base_url=config.base_url,
    )


__all__ = [
    "AnthropicProvider",
    "BaseLLMProvider",
    "LLMProviderError",
    "MockProvider",
    "OpenAICompatibleProvider",
    "StreamCallback",
    "create_provider",
    "iter_sse_events",
]
