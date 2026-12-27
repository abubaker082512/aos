from __future__ import annotations

import json
import re
from typing import Any

from backend.core.config import settings
from backend.core.db import master_conn
from backend.core.security import decrypt_secret, encrypt_secret

VALID_CHANNEL_TYPES = {"VOICE", "WHATSAPP", "WIDGET"}

_SCHEMA_ENSURED = False


def ensure_channels_schema() -> None:
    global _SCHEMA_ENSURED
    if _SCHEMA_ENSURED:
        return
    with master_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tenant_phone_channels (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                tenant_id UUID NOT NULL REFERENCES platform_tenants(id) ON DELETE CASCADE,
                channel_type VARCHAR(30) NOT NULL CHECK (channel_type IN ('VOICE', 'WHATSAPP', 'WIDGET')),
                provider VARCHAR(60) NOT NULL DEFAULT 'BYOC_SIP',
                phone_number VARCHAR(40),
                display_name VARCHAR(160),
                config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                credentials_cipher TEXT,
                status VARCHAR(30) NOT NULL DEFAULT 'NOT_CONFIGURED'
                    CHECK (status IN ('NOT_CONFIGURED', 'CONFIGURED', 'CONNECTED', 'ERROR')),
                last_tested_at TIMESTAMPTZ,
                last_test_message TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE (tenant_id, channel_type)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_tenant_phone_channels_phone
            ON tenant_phone_channels(phone_number)
            WHERE phone_number IS NOT NULL
            """
        )
    _SCHEMA_ENSURED = True


def _clean_phone(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    normalized = re.sub(r"[\s().-]", "", raw)
    if not re.fullmatch(r"\+[1-9]\d{6,14}", normalized):
        raise ValueError("Phone number must be in E.164 format (for example +971501234567).")
    return normalized


def _default_channel(channel_type: str, tenant: dict[str, Any]) -> dict[str, Any]:
    slug = str(tenant.get("slug") or "")
    business_name = str(tenant.get("business_name") or "Workspace")
    if channel_type == "VOICE":
        return {
            "channel_type": "VOICE",
            "provider": "BYOC_SIP",
            "phone_number": "",
            "display_name": f"{business_name} Voice AI",
            "status": "NOT_CONFIGURED",
            "has_credentials": False,
            "config": {
                "language": "en-AE",
                "voice_profile": "Professional UAE Assistant",
                "ai_disclosure": f"Hello, you are speaking with the AI assistant for {business_name}. This call may be recorded for quality.",
                "sip_domain": "",
                "account_sid": "",
                "calling_window_start": "09:00",
                "calling_window_end": "18:00",
                "dncr_enabled": True,
            },
            "webhooks": {
                "inbound_voice": f"/voice/twilio/{slug}/inbound",
                "status_callback": f"/voice/twilio/{slug}/status",
            },
        }
    if channel_type == "WHATSAPP":
        return {
            "channel_type": "WHATSAPP",
            "provider": "META_CLOUD_API",
            "phone_number": "",
            "display_name": f"{business_name} WhatsApp",
            "status": "NOT_CONFIGURED",
            "has_credentials": False,
            "config": {
                "waba_id": "",
                "phone_number_id": "",
                "verify_token": f"agentos-{slug}-verify",
                "auto_reply_enabled": True,
            },
            "webhooks": {
                "inbound_whatsapp": f"/webhooks/twilio/{slug}/campaign-whatsapp/inbound",
                "status_callback": f"/webhooks/twilio/{slug}/campaign-whatsapp/status",
            },
        }
    return {
        "channel_type": "WIDGET",
        "provider": "AGENTOS_WIDGET",
        "phone_number": None,
        "display_name": f"{business_name} Assistant",
        "status": "CONNECTED",
        "has_credentials": False,
        "config": {
            "enabled": True,
            "accent_color": "#0176d3",
            "position": "bottom-right",
            "welcome_message": f"Hi! Welcome to {business_name}. How can I help you today?",
            "allowed_domains": "*",
        },
        "webhooks": {
            "session_api": f"/t/{slug}/api/website-brain/session",
        },
    }


def list_tenant_channels(tenant: dict[str, Any], *, base_url: str = "") -> dict[str, Any]:
    ensure_channels_schema()
    tenant_id = tenant["id"]
    out: dict[str, dict[str, Any]] = {
        ctype: _default_channel(ctype, tenant) for ctype in ("VOICE", "WHATSAPP", "WIDGET")
    }
    with master_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, channel_type, provider, phone_number, display_name,
                   config_json, credentials_cipher, status, last_tested_at, last_test_message, updated_at
            FROM tenant_phone_channels
            WHERE tenant_id=%s
            """,
            (tenant_id,),
        ).fetchall()
    for row in rows:
        ctype = row["channel_type"]
        if ctype not in out:
            continue
        item = out[ctype]
        item["id"] = str(row["id"])
        item["provider"] = row["provider"] or item["provider"]
        item["phone_number"] = row["phone_number"] or ""
        item["display_name"] = row["display_name"] or item["display_name"]
        item["status"] = row["status"] or item["status"]
        item["has_credentials"] = bool(row["credentials_cipher"])
        item["last_tested_at"] = row["last_tested_at"]
        item["last_test_message"] = row["last_test_message"]
        item["updated_at"] = row["updated_at"]
        if isinstance(row["config_json"], dict):
            item["config"].update(row["config_json"])

    # Prefix full public URLs for easy copy-paste
    origin = (base_url or settings.twilio_public_base_url or "").rstrip("/")
    for item in out.values():
        if origin and "webhooks" in item:
            item["webhooks"] = {k: f"{origin}{v}" if str(v).startswith("/") else v for k, v in item["webhooks"].items()}

    slug = str(tenant.get("slug") or "")
    widget_src = f"{origin}/static/js/agentos_widget.js" if origin else "/static/js/agentos_widget.js"
    widget_cfg = out["WIDGET"]["config"]
    out["WIDGET"]["embed_snippet"] = (
        f'<script src="{widget_src}" '
        f'data-tenant="{slug}" '
        f'data-title="{out["WIDGET"]["display_name"]}" '
        f'data-color="{widget_cfg.get("accent_color", "#0176d3")}" '
        f'async></script>'
    )
    return out


def get_voice_channel_with_secret(tenant: dict[str, Any]) -> dict[str, Any] | None:
    ensure_channels_schema()
    with master_conn() as conn:
        row = conn.execute(
            """
            SELECT provider, phone_number, display_name, config_json, credentials_cipher, status
            FROM tenant_phone_channels
            WHERE tenant_id=%s AND channel_type='VOICE'
            """,
            (tenant["id"],),
        ).fetchone()
    if not row:
        return None
    creds: dict[str, Any] = {}
    if row["credentials_cipher"]:
        try:
            creds = json.loads(decrypt_secret(row["credentials_cipher"]))
        except Exception:
            creds = {}
    return {
        "provider": row["provider"],
        "phone_number": row["phone_number"],
        "display_name": row["display_name"],
        "config": row["config_json"] if isinstance(row["config_json"], dict) else {},
        "credentials": creds,
        "status": row["status"],
    }


def save_tenant_channel(
    tenant: dict[str, Any],
    channel_type: str,
    data: dict[str, Any],
    *,
    base_url: str = "",
) -> dict[str, Any]:
    ensure_channels_schema()
    ctype = str(channel_type or "").strip().upper()
    if ctype not in VALID_CHANNEL_TYPES:
        raise ValueError("Unsupported channel type.")

    existing = list_tenant_channels(tenant, base_url=base_url)[ctype]
    provider = str(data.get("provider") or existing["provider"]).strip().upper()[:60]
    display_name = str(data.get("display_name") or existing["display_name"]).strip()[:160]
    phone_number = _clean_phone(data.get("phone_number")) if ctype in {"VOICE", "WHATSAPP"} else None

    merged_config = dict(existing["config"])
    if isinstance(data.get("config"), dict):
        for k, v in data["config"].items():
            merged_config[str(k)[:60]] = v

    # Encrypt new secrets if supplied; otherwise preserve existing encrypted secrets
    raw_secret = data.get("credentials") if isinstance(data.get("credentials"), dict) else None
    new_cipher: str | None = None
    with master_conn() as conn:
        prev = conn.execute(
            "SELECT credentials_cipher FROM tenant_phone_channels WHERE tenant_id=%s AND channel_type=%s",
            (tenant["id"], ctype),
        ).fetchone()
        prev_cipher = prev["credentials_cipher"] if prev else None
        if raw_secret:
            prev_creds: dict[str, Any] = {}
            if prev_cipher:
                try:
                    prev_creds = json.loads(decrypt_secret(prev_cipher))
                except Exception:
                    prev_creds = {}
            for k, v in raw_secret.items():
                if v is not None and str(v).strip():
                    prev_creds[str(k)[:60]] = str(v).strip()
            new_cipher = encrypt_secret(json.dumps(prev_creds)) if prev_creds else prev_cipher
        else:
            new_cipher = prev_cipher

        if ctype == "WIDGET":
            status = "CONNECTED" if merged_config.get("enabled", True) else "CONFIGURED"
        elif phone_number:
            status = "CONFIGURED"
        else:
            status = "NOT_CONFIGURED"

        conn.execute(
            """
            INSERT INTO tenant_phone_channels(
                tenant_id, channel_type, provider, phone_number, display_name,
                config_json, credentials_cipher, status, updated_at
            )
            VALUES(%s, %s, %s, %s, %s, %s::jsonb, %s, %s, NOW())
            ON CONFLICT(tenant_id, channel_type) DO UPDATE SET
                provider=EXCLUDED.provider,
                phone_number=EXCLUDED.phone_number,
                display_name=EXCLUDED.display_name,
                config_json=EXCLUDED.config_json,
                credentials_cipher=EXCLUDED.credentials_cipher,
                status=EXCLUDED.status,
                updated_at=NOW()
            """,
            (
                tenant["id"],
                ctype,
                provider,
                phone_number,
                display_name,
                json.dumps(merged_config),
                new_cipher,
                status,
            ),
        )
    return list_tenant_channels(tenant, base_url=base_url)[ctype]


def test_tenant_channel(tenant: dict[str, Any], channel_type: str, *, base_url: str = "") -> dict[str, Any]:
    ensure_channels_schema()
    ctype = str(channel_type or "").strip().upper()
    if ctype not in VALID_CHANNEL_TYPES:
        raise ValueError("Unsupported channel type.")
    ch = list_tenant_channels(tenant, base_url=base_url)[ctype]

    if ctype == "WIDGET":
        ok = True
        msg = "Website widget endpoint is active and ready to embed."
        new_status = "CONNECTED"
    elif ctype == "VOICE":
        if not ch.get("phone_number"):
            ok = False
            msg = "Enter a valid E.164 phone number (e.g. +971501234567) before testing."
            new_status = "NOT_CONFIGURED"
        else:
            ok = True
            msg = f"Voice BYON channel saved for {ch['phone_number']} ({ch['provider']}). Ready for SIP/Twilio webhook traffic."
            new_status = "CONNECTED"
    else:
        if not ch.get("phone_number"):
            ok = False
            msg = "Enter your WhatsApp Business E.164 phone number before testing."
            new_status = "NOT_CONFIGURED"
        else:
            ok = True
            msg = f"WhatsApp Business channel saved for {ch['phone_number']} ({ch['provider']})."
            new_status = "CONNECTED"

    with master_conn() as conn:
        conn.execute(
            """
            UPDATE tenant_phone_channels
            SET status=%s, last_tested_at=NOW(), last_test_message=%s, updated_at=NOW()
            WHERE tenant_id=%s AND channel_type=%s
            """,
            (new_status, msg, tenant["id"], ctype),
        )
    return {"ok": ok, "status": new_status, "message": msg, "channel": list_tenant_channels(tenant, base_url=base_url)[ctype]}
