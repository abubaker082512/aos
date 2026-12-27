"""
Backward-compatible provider facade.

New AgentOS Brain code should use:
- TenantBrainContext
- BaseAIProvider
- ProviderRouter

This module remains only so older imports do not immediately break.
"""

from __future__ import annotations

from backend.brain.providers.base import (
    AIProviderError as ProviderError,
    ProviderSettings,
)
from backend.brain.providers.router import create_provider


DEFAULT_MODELS = {
    "ollama": "qwen3:4b",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-6",
    "gemini": "gemini-2.5-flash",
}


def generate(
    prompt: str,
    *,
    provider: str,
    model: str | None = None,
    api_key: str | None = None,
    ollama_url: str | None = None,
    temperature: float = 0.35,
    max_tokens: int = 1200,
    structured: bool = False,
) -> str:
    adapter = create_provider(
        ProviderSettings(
            provider=provider,
            model=model or DEFAULT_MODELS.get(provider, ""),
            endpoint=ollama_url,
            api_key=api_key,
            temperature=temperature,
            enabled=True,
        )
    )

    return adapter.generate(
        prompt,
        structured=structured,
        max_tokens=max_tokens,
        temperature=temperature,
    )
