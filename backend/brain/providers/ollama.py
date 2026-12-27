from __future__ import annotations

import logging
import os
import time
from urllib.parse import urlsplit

import httpx

from backend.brain.providers.base import (
    AIProviderError,
    BaseAIProvider,
    ProviderSettings,
)
from backend.brain.providers.common import clean_model_output


logger = logging.getLogger(__name__)


class OllamaProvider(BaseAIProvider):
    DEFAULT_ENDPOINT = "http://127.0.0.1:11434/api/generate"

    def __init__(self, settings: ProviderSettings):
        super().__init__(settings)

        self.endpoint = (
            settings.endpoint
            or self.DEFAULT_ENDPOINT
        )

        parsed = urlsplit(
            self.endpoint
        )

        if (
            parsed.scheme not in {
                "http",
                "https",
            }
            or not parsed.hostname
        ):
            raise AIProviderError(
                "invalid_endpoint",
                "ollama",
            )

    def _is_qwen3(
        self,
    ) -> bool:
        return str(
            self.settings.model
            or ""
        ).lower().startswith(
            "qwen3"
        )

    def _base_options(
        self,
        *,
        max_tokens: int,
        temperature: float | None,
        compact: bool = False,
    ) -> dict:
        try:
            context_size = int(
                os.getenv(
                    "AGENTOS_LLM_CONTEXT",
                    "4096",
                )
            )
        except Exception:
            context_size = 4096

        try:
            predict_cap = int(
                os.getenv(
                    "AGENTOS_LLM_NUM_PREDICT",
                    "384",
                )
            )
        except Exception:
            predict_cap = 384

        context_size = max(
            2048,
            min(
                context_size,
                8192,
            ),
        )

        predict_cap = max(
            64,
            min(
                predict_cap,
                1024,
            ),
        )

        return {
            "num_ctx":
                context_size,

            "num_predict":
                max(
                    64,
                    min(
                        int(
                            max_tokens
                        ),
                        predict_cap,
                        512
                        if compact
                        else predict_cap,
                    ),
                ),

            "temperature":
                float(
                    self.settings.temperature
                    if temperature is None
                    else temperature
                ),
        }

    @staticmethod
    def _fast_local_test() -> bool:
        return str(
            os.getenv(
                "AGENTOS_FAST_LOCAL_TEST",
                "auto",
            )
            or "auto"
        ).strip().lower() not in {
            "0",
            "false",
            "off",
            "no",
        }

    def _request_variants(
        self,
        prompt: str,
        *,
        structured: bool,
        max_tokens: int,
        temperature: float | None,
    ) -> list[dict]:
        model = self.settings.model
        is_qwen3 = self._is_qwen3()

        variants: list[dict] = []

        preferred = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "30m"),
            "options": self._base_options(
                max_tokens=max_tokens,
                temperature=temperature,
            ),
        }

        if is_qwen3:
            preferred["think"] = False

        if structured:
            preferred["format"] = "json"

        variants.append(preferred)

        # Local testing must fail fast instead of silently running several
        # expensive qwen generations for one customer message. Runtime-level
        # recovery still performs one compact retry when required.
        if self._fast_local_test():
            return variants

        compatibility = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": self._base_options(
                max_tokens=min(max_tokens, 700),
                temperature=temperature,
                compact=True,
            ),
        }

        if is_qwen3:
            compatibility["think"] = False

        if structured:
            compatibility["format"] = "json"

        variants.append(compatibility)

        if structured:
            no_format = {
                "model": model,
                "prompt": (
                    prompt
                    + "\n\nReturn exactly one valid JSON object as plain text. "
                    "No markdown fences and no explanation."
                ),
                "stream": False,
                "options": self._base_options(
                    max_tokens=min(max_tokens, 700),
                    temperature=temperature,
                    compact=True,
                ),
            }

            if is_qwen3:
                no_format["think"] = False

            variants.append(no_format)

        qwen_prompt = (
            "/no_think\n\n" + prompt
            if is_qwen3
            else prompt
        )

        minimal = {
            "model": model,
            "prompt": (
                qwen_prompt
                if not structured
                else (
                    qwen_prompt
                    + "\n\nReturn only the requested JSON object."
                )
            ),
            "stream": False,
            "options": {
                "num_predict": max(
                    192,
                    min(
                        int(max_tokens),
                        768,
                    ),
                ),
                "temperature": float(
                    self.settings.temperature
                    if temperature is None
                    else temperature
                ),
            },
        }

        if is_qwen3:
            minimal["think"] = False

        variants.append(minimal)

        return variants

    @staticmethod
    def _response_detail(
        response: httpx.Response,
    ) -> str:
        return str(
            response.text
            or ""
        ).strip()[:700]

    def _post(
        self,
        body: dict,
    ) -> httpx.Response:
        try:
            # Fast-local mode controls how many model attempts we make,
            # not how long a valid single inference may run. The former
            # 30-second cap caused repeated provider_timeout failures on CPU.
            try:
                configured_timeout = float(
                    os.getenv("AGENTOS_LLM_TIMEOUT", "180")
                )
            except (TypeError, ValueError):
                configured_timeout = 180.0

            # Keep timeout bounded even if the environment is misconfigured.
            # An explicit value is honored regardless of fast-local mode.
            import math
            if not math.isfinite(configured_timeout):
                configured_timeout = 180.0
            configured_timeout = max(15.0, min(configured_timeout, 600.0))

            logger.info(
                "Ollama inference request starting timeout_seconds=%.0f "
                "fast_local=%s model=%s",
                configured_timeout,
                self._fast_local_test(),
                self.settings.model,
            )
            started = time.perf_counter()

            with httpx.Client(
                timeout=httpx.Timeout(
                    configured_timeout,
                    connect=10.0,
                    read=configured_timeout,
                    write=30.0,
                    pool=30.0,
                ),
                follow_redirects=False,
            ) as client:
                response = client.post(
                    self.endpoint,
                    json=body,
                )
                logger.info(
                    "Ollama inference completed status=%s elapsed_ms=%d",
                    response.status_code,
                    round((time.perf_counter() - started) * 1000),
                )
                return response

        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "provider_timeout",
                "ollama",
            ) from exc

        except httpx.HTTPError as exc:
            raise AIProviderError(
                "provider_unreachable",
                "ollama",
            ) from exc

    def generate(
        self,
        prompt: str,
        *,
        structured: bool = False,
        max_tokens: int = 800,
        temperature: float | None = None,
    ) -> str:
        variants = self._request_variants(
            prompt,
            structured=structured,
            max_tokens=max_tokens,
            temperature=temperature,
        )

        last_status = None
        last_detail = None
        saw_empty_output = False
        last_thinking_length = 0
        last_done_reason = None

        for index, body in enumerate(
            variants,
            start=1,
        ):
            attempts = 1 if self._fast_local_test() else (2 if index == 1 else 1)

            for attempt in range(attempts):
                response = self._post(body)

                if response.status_code == 404:
                    raise AIProviderError(
                        "model_or_endpoint_not_found",
                        "ollama",
                        status_code=404,
                        detail=self._response_detail(response),
                    )

                if 200 <= response.status_code < 300:
                    try:
                        payload = response.json()
                    except Exception as exc:
                        raise AIProviderError(
                            "provider_response_invalid",
                            "ollama",
                            status_code=response.status_code,
                            detail=self._response_detail(response),
                        ) from exc

                    if payload.get("done") is not True:
                        raise AIProviderError(
                            "provider_response_incomplete",
                            "ollama",
                            status_code=response.status_code,
                            detail=self._response_detail(response),
                        )

                    text = clean_model_output(
                        payload.get(
                            "response",
                            "",
                        )
                    )

                    if text:
                        return text

                    thinking = str(
                        payload.get(
                            "thinking",
                            ""
                        )
                        or ""
                    ).strip()

                    saw_empty_output = True
                    last_thinking_length = len(thinking)
                    last_done_reason = payload.get("done_reason")

                    logger.warning(
                        (
                            "Ollama empty response "
                            "variant=%s think=%s thinking_chars=%s "
                            "done_reason=%s eval_count=%s"
                        ),
                        index,
                        body.get("think"),
                        last_thinking_length,
                        last_done_reason,
                        payload.get("eval_count"),
                    )

                    break

                last_status = response.status_code
                last_detail = self._response_detail(response)

                logger.warning(
                    (
                        "Ollama request rejected "
                        "variant=%s attempt=%s status=%s detail=%s"
                    ),
                    index,
                    attempt + 1,
                    last_status,
                    last_detail,
                )

                # Fast-local mode normally makes one inference attempt. A
                # repeat-limit abort is a model-generation failure, so retry
                # it once with more sampling diversity and a shorter output
                # cap instead of returning a generic provider error at once.
                if (
                    self._fast_local_test()
                    and index == 1
                    and response.status_code == 500
                    and "token repeat limit reached" in last_detail.lower()
                ):
                    recovery = dict(body)
                    options = dict(body.get("options") or {})
                    try:
                        current_temperature = float(options.get("temperature", 0.0))
                    except (TypeError, ValueError):
                        current_temperature = 0.0
                    try:
                        requested_predict = int(options.get("num_predict", max_tokens))
                    except (TypeError, ValueError):
                        requested_predict = max_tokens
                    options.update({
                        "num_predict": max(64, min(requested_predict, 192)),
                        "temperature": max(current_temperature, 0.25),
                        "repeat_last_n": 64,
                        "repeat_penalty": 1.1,
                    })
                    recovery["options"] = options
                    variants.append(recovery)
                    logger.info(
                        "Retrying Ollama once after token repeat limit abort "
                        "with bounded output and adjusted sampler settings"
                    )
                    break

                if (
                    response.status_code
                    in {
                        429,
                        500,
                        502,
                        503,
                        504,
                    }
                    and attempt + 1 < attempts
                ):
                    time.sleep(0.6)
                    continue

                break

        if saw_empty_output:
            raise AIProviderError(
                "model_output_empty",
                "ollama",
                status_code=last_status,
                detail=(
                    "Ollama returned no final response. "
                    f"thinking_chars={last_thinking_length}, "
                    f"done_reason={last_done_reason}. "
                    "Qwen thinking was explicitly disabled in retry variants."
                ),
            )

        raise AIProviderError(
            "provider_request_rejected",
            "ollama",
            status_code=last_status,
            detail=last_detail,
        )
