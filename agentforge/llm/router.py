"""LLM Router - routes requests to the correct provider based on agent config."""

import logging
from typing import Dict, Optional

from .base import LLMProvider
from .openai_provider import OpenAIProvider
from .anthropic_provider import AnthropicProvider
from .ollama_provider import OllamaProvider
from ..config import AgentConfig, Config, ProviderConfig

logger = logging.getLogger(__name__)

_PROVIDER_CACHE: Dict[str, LLMProvider] = {}


def get_provider(
    provider_name: str,
    provider_config: Optional[ProviderConfig] = None,
) -> LLMProvider:
    cache_key = f"{provider_name}:{provider_config.api_key if provider_config else ''}:{provider_config.base_url if provider_config else ''}"

    if cache_key in _PROVIDER_CACHE:
        return _PROVIDER_CACHE[cache_key]

    if provider_name == "openai":
        provider = OpenAIProvider(
            api_key=provider_config.api_key if provider_config else None,
            base_url=provider_config.base_url if provider_config else None,
            default_model="gpt-4o",
        )
    elif provider_name == "anthropic":
        provider = AnthropicProvider(
            api_key=provider_config.api_key if provider_config else None,
            base_url=provider_config.base_url if provider_config else None,
            default_model="claude-3-5-sonnet-20241022",
        )
    elif provider_name == "ollama":
        provider = OllamaProvider(
            base_url=provider_config.base_url if provider_config else None,
            default_model="llama3",
        )
    else:
        raise ValueError(f"Unknown provider: {provider_name}")

    _PROVIDER_CACHE[cache_key] = provider
    return provider


class LLMRouter:
    def __init__(self, config: Config):
        self.config = config
        self._providers: Dict[str, LLMProvider] = {}

    def get_provider_for_agent(self, agent_config: AgentConfig) -> LLMProvider:
        provider_name = agent_config.provider
        provider_config = self.config.providers.get(provider_name)

        key = f"{provider_name}:{agent_config.agent_id}"
        if key not in self._providers:
            self._providers[key] = get_provider(provider_name, provider_config)
        return self._providers[key]

    def clear_cache(self) -> None:
        self._providers.clear()
        _PROVIDER_CACHE.clear()