from __future__ import annotations

from backend.brain.providers.anthropic import AnthropicProvider
from backend.brain.providers.base import (
    AIProviderError,
    BaseAIProvider,
    ProviderSettings,
)
from backend.brain.providers.gemini import GeminiProvider
from backend.brain.providers.ollama import OllamaProvider
from backend.brain.providers.openai import OpenAIProvider


PROVIDER_CLASSES = {
    "ollama": OllamaProvider,
    "openai": OpenAIProvider,
    "anthropic": AnthropicProvider,
    "gemini": GeminiProvider,
}


def create_provider(
    settings: ProviderSettings,
) -> BaseAIProvider:
    provider_name = (
        settings.provider
        or "ollama"
    ).strip().lower()

    provider_class = PROVIDER_CLASSES.get(provider_name)

    if not provider_class:
        raise AIProviderError(
            "unsupported_provider",
            provider_name,
        )

    return provider_class(settings)
