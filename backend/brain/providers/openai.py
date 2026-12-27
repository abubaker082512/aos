from __future__ import annotations

import httpx

from backend.brain.providers.base import (
    AIProviderError,
    BaseAIProvider,
    ProviderSettings,
)
from backend.brain.providers.common import clean_model_output


class OpenAIProvider(BaseAIProvider):
    DEFAULT_ENDPOINT = "https://api.openai.com/v1/chat/completions"

    def __init__(self, settings: ProviderSettings):
        super().__init__(settings)
        self.endpoint = settings.endpoint or self.DEFAULT_ENDPOINT

        if not settings.api_key:
            raise AIProviderError("provider_key_missing", "openai")

    def generate(
        self,
        prompt: str,
        *,
        structured: bool = False,
        max_tokens: int = 800,
        temperature: float | None = None,
    ) -> str:
        body = {
            "model": self.settings.model,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "max_completion_tokens": max(128, min(int(max_tokens), 4096)),
            "temperature": float(
                self.settings.temperature
                if temperature is None
                else temperature
            ),
        }

        if structured:
            body["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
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
            raise AIProviderError("provider_timeout", "openai") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError("provider_unreachable", "openai") from exc

        if response.status_code in {401, 403}:
            raise AIProviderError("provider_auth_failed", "openai")
        if response.status_code == 429:
            raise AIProviderError("provider_rate_limited", "openai")
        if not 200 <= response.status_code < 300:
            raise AIProviderError("provider_request_rejected", "openai")

        try:
            payload = response.json()
            text = (
                ((payload.get("choices") or [{}])[0].get("message") or {})
                .get("content", "")
            )
        except Exception as exc:
            raise AIProviderError("provider_response_invalid", "openai") from exc

        text = clean_model_output(text)

        if not text:
            raise AIProviderError("model_output_empty", "openai")

        return text
