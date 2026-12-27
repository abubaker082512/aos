from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderSettings:
    provider: str
    model: str
    endpoint: str | None
    api_key: str | None
    temperature: float
    enabled: bool = True


class AIProviderError(RuntimeError):
    def __init__(
        self,
        code: str,
        provider: str,
        *,
        status_code: int | None = None,
        detail: str | None = None,
    ):
        self.code = code
        self.provider = provider
        self.status_code = status_code
        self.detail = detail
        super().__init__(code)


class BaseAIProvider(ABC):
    """
    Provider-neutral interface used by AgentOS Brain.

    Brain code should depend on this interface only.
    It must not contain OpenAI / Gemini / Ollama specific HTTP code.
    """

    def __init__(self, settings: ProviderSettings):
        self.settings = settings

    @property
    def provider_name(self) -> str:
        return self.settings.provider

    @property
    def model_name(self) -> str:
        return self.settings.model

    @abstractmethod
    def generate(
        self,
        prompt: str,
        *,
        structured: bool = False,
        max_tokens: int = 800,
        temperature: float | None = None,
    ) -> str:
        raise NotImplementedError

    def health_check(self) -> str:
        return self.generate(
            "Reply with exactly: AgentOS provider connection successful.",
            structured=False,
            max_tokens=64,
            temperature=0.0,
        )
