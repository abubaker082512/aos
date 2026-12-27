# Replace the provider-specific configuration section at the top of
# backend/brain/service.py with these imports/functions.

from backend.brain.context import build_tenant_brain_context
from backend.brain.provider_config import (
    get_provider_config,
    save_provider_config,
)
from backend.brain.providers.base import AIProviderError


def get_settings(
    tenant: dict[str, Any],
    include_secret: bool = False,
) -> dict[str, Any]:
    result = get_provider_config(
        tenant,
        include_secret=include_secret,
    )

    # Current Brain UI still expects `ollama_url`.
    result["ollama_url"] = result.get("endpoint")

    return result


def save_settings(
    tenant: dict[str, Any],
    data: dict[str, Any],
) -> dict[str, Any]:
    result = save_provider_config(
        tenant,
        data,
    )

    result["ollama_url"] = result.get("endpoint")

    return result


def test_provider(
    tenant: dict[str, Any],
) -> dict[str, Any]:
    config = get_provider_config(
        tenant,
        include_secret=True,
    )

    context = build_tenant_brain_context(
        tenant,
        {
            "id": "00000000-0000-0000-0000-000000000000",
            "full_name": "Provider Health Check",
            "role": "SYSTEM",
        },
    )

    try:
        reply = context.provider.health_check()
    except AIProviderError as exc:
        raise ValueError(
            f"AI provider test failed: {exc.code}"
        ) from exc

    return {
        "ok": True,
        "provider": config["provider"],
        "model": config["model"],
        "reply": reply,
    }
