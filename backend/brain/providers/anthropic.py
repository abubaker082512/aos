from __future__ import annotations

import httpx

from backend.brain.providers.base import (
    AIProviderError,
    BaseAIProvider,
    ProviderSettings,
)
from backend.brain.providers.common import clean_model_output


class AnthropicProvider(BaseAIProvider):
    DEFAULT_ENDPOINT = "https://api.anthropic.com/v1/messages"

    def __init__(self, settings: ProviderSettings):
        super().__init__(settings)
        self.endpoint = settings.endpoint or self.DEFAULT_ENDPOINT

        if not settings.api_key:
            raise AIProviderError("provider_key_missing", "anthropic")

    def generate(
        self,
        prompt: str,
        *,
        structured: bool = False,
        max_tokens: int = 800,
        temperature: float | None = None,
    ) -> str:
        json_instruction = (
            "\n\nReturn valid JSON only."
            if structured
            else ""
        )

        body = {
            "model": self.settings.model,
            "messages": [
                {
                    "role": "user",
                    "content": prompt + json_instruction,
                }
            ],
            "max_tokens": max(128, min(int(max_tokens), 4096)),
            "temperature": float(
                self.settings.temperature
                if temperature is None
                else temperature
            ),
        }

        headers = {
            "x-api-key": self.settings.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

        try:
            with httpx.Client(timeout=120.0) as client:
                response = client.post(
                    self.endpoint,
                    headers=headers,
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise AIProviderError("provider_timeout", "anthropic") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError("provider_unreachable", "anthropic") from exc

        if response.status_code in {401, 403}:
            raise AIProviderError("provider_auth_failed", "anthropic")
        if response.status_code == 429:
            raise AIProviderError("provider_rate_limited", "anthropic")
        if not 200 <= response.status_code < 300:
            raise AIProviderError("provider_request_rejected", "anthropic")

        try:
            payload = response.json()
            text = "".join(
                item.get("text", "")
                for item in payload.get("content", [])
                if item.get("type") == "text"
            )
        except Exception as exc:
            raise AIProviderError(
                "provider_response_invalid",
                "anthropic",
            ) from exc

        text = clean_model_output(text)

        if not text:
            raise AIProviderError("model_output_empty", "anthropic")

        return text
