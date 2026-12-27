from __future__ import annotations

from typing import Any

from backend.brain.providers.base import ProviderSettings
from backend.core.db import master_conn
from backend.core.security import decrypt_secret, encrypt_secret
from backend.tenant.service import tenant_conn


DEFAULTS = {
    "ollama": {
        "model": "qwen3:4b",
        "endpoint": "http://127.0.0.1:11434/api/generate",
    },
    "openai": {
        "model": "gpt-4o-mini",
        "endpoint": None,
    },
    "anthropic": {
        "model": "claude-sonnet-4-6",
        "endpoint": None,
    },
    "gemini": {
        "model": "gemini-3.1-flash-lite",
        "endpoint": None,
    },
}


def _legacy_tenant_settings(
    tenant: dict[str, Any],
) -> dict[str, Any] | None:
    """
    Temporary compatibility fallback.

    Existing Phase 2F installations stored provider settings
    inside each tenant DB. Phase 2G moves provider routing to
    the Master DB, but this fallback prevents current tenants
    from breaking before migration.
    """

    try:
        with tenant_conn(tenant) as conn:
            exists = conn.execute(
                "SELECT to_regclass('public.brain_settings') AS table_name"
            ).fetchone()

            if not exists or not exists["table_name"]:
                return None

            row = conn.execute(
                """
                SELECT
                    enabled,
                    provider,
                    model,
                    api_key_cipher,
                    ollama_url,
                    temperature
                FROM brain_settings
                WHERE id=1
                """
            ).fetchone()

        if not row:
            return None

        return {
            "enabled": bool(row["enabled"]),
            "provider": row["provider"],
            "model": row["model"],
            "endpoint": row["ollama_url"],
            "api_key_cipher": row["api_key_cipher"],
            "temperature": float(row["temperature"] or 0.35),
            "source": "legacy_tenant_db",
        }

    except Exception:
        return None


def get_provider_config(
    tenant: dict[str, Any],
    *,
    include_secret: bool = False,
) -> dict[str, Any]:
    tenant_id = tenant["id"]

    with master_conn() as conn:
        row = conn.execute(
            """
            SELECT
                tenant_id,
                provider,
                model,
                endpoint,
                api_key_cipher,
                temperature,
                enabled,
                provider_locked_by_platform,
                config_version,
                updated_at
            FROM tenant_ai_providers
            WHERE tenant_id=%s
            """,
            (tenant_id,),
        ).fetchone()

    if row:
        result = dict(row)
        cipher = result.pop("api_key_cipher", None)
        result["has_api_key"] = bool(cipher)
        result["source"] = "master"

        if include_secret:
            result["api_key"] = (
                decrypt_secret(cipher)
                if cipher
                else None
            )

        return result

    legacy = _legacy_tenant_settings(tenant)

    if legacy:
        cipher = legacy.pop("api_key_cipher", None)
        legacy["has_api_key"] = bool(cipher)
        legacy["provider_locked_by_platform"] = False
        legacy["config_version"] = 0

        if include_secret:
            legacy["api_key"] = (
                decrypt_secret(cipher)
                if cipher
                else None
            )

        return legacy

    default = DEFAULTS["ollama"]

    return {
        "tenant_id": tenant_id,
        "provider": "ollama",
        "model": default["model"],
        "endpoint": default["endpoint"],
        "temperature": 0.35,
        "enabled": True,
        "provider_locked_by_platform": False,
        "config_version": 1,
        "has_api_key": False,
        "source": "default",
        **({"api_key": None} if include_secret else {}),
    }


def save_provider_config(
    tenant: dict[str, Any],
    data: dict[str, Any],
    *,
    allow_locked_update: bool = False,
) -> dict[str, Any]:
    current = get_provider_config(
        tenant,
        include_secret=True,
    )

    if (
        current.get("provider_locked_by_platform")
        and not allow_locked_update
    ):
        raise ValueError(
            "AI provider configuration is locked by Platform Admin."
        )

    provider = str(
        data.get("provider")
        or current.get("provider")
        or "ollama"
    ).strip().lower()

    if provider not in DEFAULTS:
        raise ValueError("Unsupported AI provider.")

    default = DEFAULTS[provider]

    model = str(
        data.get("model")
        or default["model"]
    ).strip()

    endpoint_value = data.get("endpoint")

    # Backward compatibility with current UI field.
    if endpoint_value in (None, ""):
        endpoint_value = data.get("ollama_url")

    endpoint = (
        str(endpoint_value).strip()
        if endpoint_value
        else default["endpoint"]
    )

    try:
        temperature = float(
            data.get(
                "temperature",
                current.get("temperature", 0.35),
            )
        )
    except Exception:
        temperature = 0.35

    temperature = max(0.0, min(1.0, temperature))
    enabled = bool(data.get("enabled", True))

    supplied_key = str(
        data.get("api_key")
        or ""
    ).strip()

    key_cipher = (
        encrypt_secret(supplied_key)
        if supplied_key
        else (
            encrypt_secret(current["api_key"])
            if current.get("api_key")
            else None
        )
    )

    with master_conn() as conn:
        conn.execute(
            """
            INSERT INTO tenant_ai_providers(
                tenant_id,
                provider,
                model,
                endpoint,
                api_key_cipher,
                temperature,
                enabled,
                provider_locked_by_platform,
                config_version,
                updated_at
            )
            VALUES(
                %s,%s,%s,%s,%s,%s,%s,%s,1,NOW()
            )
            ON CONFLICT(tenant_id)
            DO UPDATE SET
                provider=EXCLUDED.provider,
                model=EXCLUDED.model,
                endpoint=EXCLUDED.endpoint,
                api_key_cipher=EXCLUDED.api_key_cipher,
                temperature=EXCLUDED.temperature,
                enabled=EXCLUDED.enabled,
                provider_locked_by_platform=EXCLUDED.provider_locked_by_platform,
                config_version=tenant_ai_providers.config_version+1,
                updated_at=NOW()
            """,
            (
                tenant["id"],
                provider,
                model,
                endpoint,
                key_cipher,
                temperature,
                enabled,
                bool(
                    data.get(
                        "provider_locked_by_platform",
                        current.get("provider_locked_by_platform", False),
                    )
                ),
            ),
        )

    return get_provider_config(tenant)


def to_provider_settings(
    tenant: dict[str, Any],
) -> ProviderSettings:
    config = get_provider_config(
        tenant,
        include_secret=True,
    )

    if not config.get("enabled", True):
        raise ValueError(
            "AI Brain is disabled for this workspace."
        )

    return ProviderSettings(
        provider=config["provider"],
        model=config["model"],
        endpoint=config.get("endpoint"),
        api_key=config.get("api_key"),
        temperature=float(config.get("temperature") or 0.35),
        enabled=bool(config.get("enabled", True)),
    )
