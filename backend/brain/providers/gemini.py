from __future__ import annotations

import time
from urllib.parse import quote

import httpx

from backend.brain.providers.base import (
    AIProviderError,
    BaseAIProvider,
    ProviderSettings,
)
from backend.brain.providers.common import clean_model_output


class GeminiProvider(BaseAIProvider):
    DEFAULT_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
    FALLBACK_MODELS = ("gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-flash-latest")

    def __init__(self, settings: ProviderSettings):
        super().__init__(settings)

        if not settings.api_key:
            raise AIProviderError("provider_key_missing", "gemini")

    def generate(
        self,
        prompt: str,
        *,
        structured: bool = False,
        max_tokens: int = 800,
        temperature: float | None = None,
    ) -> str:
        base_config = {
            "maxOutputTokens": max(512, min(int(max_tokens), 2048)),
            "temperature": float(
                self.settings.temperature
                if temperature is None
                else temperature
            ),
        }

        if structured:
            base_config["responseMimeType"] = "application/json"

        headers = {
            "x-goog-api-key": self.settings.api_key,
            "Content-Type": "application/json",
        }

        if self.settings.endpoint:
            targets = [(self.settings.model, self.settings.endpoint)]
        else:
            models = [self.settings.model] + [
                m for m in self.FALLBACK_MODELS if m != self.settings.model
            ]
            targets = [
                (m, f"{self.DEFAULT_BASE}/{quote(m, safe='')}:generateContent")
                for m in models
            ]

        response = None
        last_error: Exception | None = None
        for idx, (model_name, endpoint) in enumerate(targets):
            cfg = dict(base_config)
            if "3.1-flash-lite" in model_name:
                cfg["thinkingConfig"] = {"thinkingBudget": 0}
            body = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": cfg,
            }
            for attempt in range(2):
                try:
                    with httpx.Client(timeout=12.0) as client:
                        response = client.post(
                            endpoint,
                            headers=headers,
                            json=body,
                        )
                except httpx.TimeoutException as exc:
                    last_error = exc
                    if attempt == 0:
                        time.sleep(0.4)
                        continue
                    break
                except httpx.HTTPError as exc:
                    raise AIProviderError("provider_unreachable", "gemini") from exc

                if response.status_code == 400 and "thinkingConfig" in body["generationConfig"]:
                    body["generationConfig"].pop("thinkingConfig", None)
                    continue
                if response.status_code in {500, 502, 503, 504}:
                    if attempt == 0:
                        time.sleep(0.6)
                        continue
                    break
                if response.status_code == 404 and idx < len(targets) - 1:
                    break
                break
            if response is not None and 200 <= response.status_code < 300:
                break

        if response is None:
            raise AIProviderError("provider_timeout", "gemini") from last_error

        if response.status_code in {401, 403}:
            raise AIProviderError("provider_auth_failed", "gemini")
        if response.status_code == 429:
            raise AIProviderError("provider_rate_limited", "gemini")
        if not 200 <= response.status_code < 300:
            raise AIProviderError("provider_request_rejected", "gemini")

        try:
            payload = response.json()
            candidate = (payload.get("candidates") or [{}])[0]
            text = "".join(
                item.get("text", "")
                for item in (
                    (candidate.get("content") or {}).get("parts")
                    or []
                )
                if not item.get("thought")
            )
        except Exception as exc:
            raise AIProviderError("provider_response_invalid", "gemini") from exc

        text = clean_model_output(text)

        if not text:
            raise AIProviderError("model_output_empty", "gemini")

        return text
