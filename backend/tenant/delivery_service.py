from __future__ import annotations

from email.message import EmailMessage
import json
import logging
import secrets
import smtplib
from typing import Any

import httpx

from backend.brain.channels import website_handoff
from backend.core.config import settings
from backend.core.db import master_conn
from backend.core.security import decrypt_secret
from backend.tenant.service import tenant_conn

logger = logging.getLogger(__name__)


def ensure_viewing_links_schema(tenant: dict[str, Any]) -> None:
    with tenant_conn(tenant) as conn:
        exists = conn.execute("SELECT to_regclass('public.viewing_share_links') AS t").fetchone()
        if exists and exists["t"]:
            return
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS viewing_share_links (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                token VARCHAR(64) NOT NULL UNIQUE,
                lead_id UUID REFERENCES leads(id) ON DELETE SET NULL,
                customer_name VARCHAR(180),
                customer_phone VARCHAR(60),
                customer_email VARCHAR(220),
                property_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                request_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                preferred_time_text VARCHAR(300),
                delivery_channel VARCHAR(30),
                delivery_status VARCHAR(40) NOT NULL DEFAULT 'CREATED',
                delivery_detail TEXT,
                status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_viewing_share_links_token ON viewing_share_links(token)"
        )


def _public_origin() -> str:
    return (settings.public_base_url or settings.twilio_public_base_url or "").rstrip("/")


def create_viewing_schedule_link(
    tenant: dict[str, Any],
    *,
    lead_id: str | None,
    property_ids: list[str],
    preferred_time: str | None = None,
    customer_name: str | None = None,
    customer_phone: str | None = None,
    customer_email: str | None = None,
    delivery_channel: str | None = None,
    base_url: str | None = None,
) -> dict[str, Any]:
    ensure_viewing_links_schema(tenant)
    clean_prop_ids = [str(pid).strip() for pid in (property_ids or []) if str(pid or "").strip()]
    request_ids: list[str] = []
    for pid in clean_prop_ids:
        req_id = website_handoff.save_request(
            tenant,
            lead_id=lead_id,
            kind="VIEWING",
            property_id=pid,
            preferred_time=preferred_time,
        )
        if req_id:
            request_ids.append(req_id)

    token = secrets.token_urlsafe(18)
    with tenant_conn(tenant) as conn:
        props = []
        if clean_prop_ids:
            props = list(
                conn.execute(
                    """
                    SELECT id, reference_number, title, area, community, building, purpose, bedrooms, price
                    FROM properties
                    WHERE id::text = ANY(%s)
                    """,
                    (clean_prop_ids,),
                ).fetchall()
            )
        conn.execute(
            """
            INSERT INTO viewing_share_links(
                token, lead_id, customer_name, customer_phone, customer_email,
                property_ids_json, request_ids_json, preferred_time_text,
                delivery_channel, delivery_status, status
            )
            VALUES(%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, 'CREATED', 'PENDING')
            """,
            (
                token,
                lead_id,
                (customer_name or "")[:180] or None,
                (customer_phone or "")[:60] or None,
                (customer_email or "")[:220] or None,
                json.dumps(clean_prop_ids),
                json.dumps(request_ids),
                (preferred_time or "")[:300] or None,
                (delivery_channel or "").upper()[:30] or None,
            ),
        )

    slug = str(tenant.get("slug") or "")
    origin = (base_url or _public_origin()).rstrip("/")
    path = f"/t/{slug}/schedule/{token}"
    url = f"{origin}{path}" if origin else path
    return {
        "token": token,
        "url": url,
        "path": path,
        "request_ids": request_ids,
        "properties": [dict(p) for p in props],
        "preferred_time": preferred_time,
    }


def get_viewing_schedule_by_token(tenant: dict[str, Any], token: str) -> dict[str, Any] | None:
    ensure_viewing_links_schema(tenant)
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT id, token, lead_id, customer_name, customer_phone, customer_email,
                   property_ids_json, request_ids_json, preferred_time_text,
                   delivery_channel, delivery_status, status, created_at
            FROM viewing_share_links
            WHERE token=%s
            LIMIT 1
            """,
            (token,),
        ).fetchone()
        if not row:
            return None
        prop_ids = [str(x) for x in (row.get("property_ids_json") or [])]
        properties: list[dict[str, Any]] = []
        if prop_ids:
            properties = list(
                conn.execute(
                    """
                    SELECT p.id, p.reference_number, p.title, p.purpose, p.property_type,
                           p.area, p.community, p.building, p.bedrooms, p.bathrooms, p.price, p.size, p.size_unit,
                           (SELECT m.file_url FROM property_media m
                            WHERE m.property_id=p.id AND m.media_type='IMAGE'
                            ORDER BY m.display_order ASC, m.created_at ASC LIMIT 1) AS cover_image
                    FROM properties p
                    WHERE p.id::text = ANY(%s)
                    """,
                    (prop_ids,),
                ).fetchall()
            )
    return {
        **dict(row),
        "properties": [dict(p) for p in properties],
    }


def update_viewing_schedule_time(tenant: dict[str, Any], token: str, preferred_time_text: str) -> bool:
    ensure_viewing_links_schema(tenant)
    clean_time = str(preferred_time_text or "").strip()[:300]
    if not clean_time:
        return False
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            UPDATE viewing_share_links
            SET preferred_time_text=%s, updated_at=NOW()
            WHERE token=%s
            RETURNING request_ids_json
            """,
            (clean_time, token),
        ).fetchone()
        if not row:
            return False
        req_ids = [str(x) for x in (row.get("request_ids_json") or [])]
        if req_ids:
            conn.execute(
                "UPDATE brain_agent_requests SET preferred_time_text=%s, updated_at=NOW() WHERE id::text = ANY(%s)",
                (clean_time, req_ids),
            )
    return True


def _whatsapp_channel(tenant: dict[str, Any]) -> dict[str, Any] | None:
    with master_conn() as conn:
        exists = conn.execute("SELECT to_regclass('public.tenant_phone_channels') AS t").fetchone()
        if not exists or not exists["t"]:
            return None
        row = conn.execute(
            """
            SELECT provider, phone_number, config_json, credentials_cipher, status
            FROM tenant_phone_channels
            WHERE tenant_id=%s AND channel_type='WHATSAPP'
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
        "config": row["config_json"] if isinstance(row["config_json"], dict) else {},
        "credentials": creds,
    }


def _send_whatsapp(tenant: dict[str, Any], to_phone: str, body_text: str) -> dict[str, Any]:
    ch = _whatsapp_channel(tenant)
    if not ch:
        return {"channel": "whatsapp", "status": "QUEUED_NO_PROVIDER", "detail": "WhatsApp channel not configured in Channels & Phones."}
    provider = str(ch.get("provider") or "").upper()
    cfg = ch.get("config") or {}
    creds = ch.get("credentials") or {}
    clean_to = "".join(c for c in str(to_phone or "") if c.isdigit() or c == "+")
    if not clean_to:
        return {"channel": "whatsapp", "status": "SKIPPED_NO_PHONE", "detail": "Customer phone number is missing."}

    if provider == "META_CLOUD_API":
        token = creds.get("access_token")
        phone_id = cfg.get("phone_number_id")
        if not token or not phone_id:
            return {"channel": "whatsapp", "status": "QUEUED_NO_PROVIDER", "detail": "Meta Phone Number ID or Access Token missing."}
        url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "to": clean_to.lstrip("+"),
            "type": "text",
            "text": {"preview_url": True, "body": body_text},
        }
        try:
            r = httpx.post(url, headers={"Authorization": f"Bearer {token}"}, json=payload, timeout=12)
            if 200 <= r.status_code < 300:
                return {"channel": "whatsapp", "status": "SENT", "detail": "Sent via Meta WhatsApp Cloud API."}
            return {"channel": "whatsapp", "status": "FAILED", "detail": f"Meta API HTTP {r.status_code}"}
        except Exception as exc:
            return {"channel": "whatsapp", "status": "FAILED", "detail": str(exc)}

    if provider == "TWILIO_WHATSAPP":
        sid = cfg.get("waba_id") or settings.twilio_account_sid
        tok = creds.get("access_token") or settings.twilio_auth_token
        from_num = ch.get("phone_number")
        if not sid or not tok or not from_num:
            return {"channel": "whatsapp", "status": "QUEUED_NO_PROVIDER", "detail": "Twilio WhatsApp credentials missing."}
        url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
        try:
            r = httpx.post(
                url,
                data={"From": f"whatsapp:{from_num}", "To": f"whatsapp:{clean_to}", "Body": body_text},
                auth=(sid, tok),
                timeout=12,
            )
            if 200 <= r.status_code < 300:
                return {"channel": "whatsapp", "status": "SENT", "detail": "Sent via Twilio WhatsApp."}
            return {"channel": "whatsapp", "status": "FAILED", "detail": f"Twilio HTTP {r.status_code}"}
        except Exception as exc:
            return {"channel": "whatsapp", "status": "FAILED", "detail": str(exc)}

    return {"channel": "whatsapp", "status": "QUEUED_NO_PROVIDER", "detail": f"Unsupported provider {provider}."}


def _send_email(tenant: dict[str, Any], to_email: str, subject: str, text_body: str, html_body: str) -> dict[str, Any]:
    if not to_email or "@" not in to_email:
        return {"channel": "email", "status": "SKIPPED_NO_EMAIL", "detail": "Customer email is missing."}
    if not (settings.smtp_host and settings.smtp_user and settings.smtp_password):
        return {"channel": "email", "status": "QUEUED_NO_PROVIDER", "detail": "SMTP settings are not configured on server (.env)."}
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.smtp_from_email or settings.smtp_user
        msg["To"] = to_email
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=12) as server:
            server.starttls()
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
        return {"channel": "email", "status": "SENT", "detail": f"Email sent to {to_email}."}
    except Exception as exc:
        logger.exception("SMTP email delivery failed")
        return {"channel": "email", "status": "FAILED", "detail": str(exc)}


def send_schedule_link(
    tenant: dict[str, Any],
    *,
    token: str,
    link_url: str,
    customer_name: str,
    properties: list[dict[str, Any]],
    preferred_time: str | None,
    channel: str,
    phone: str | None,
    email: str | None,
) -> list[dict[str, Any]]:
    biz = str(tenant.get("business_name") or "AgentOS Real Estate")
    prop_lines = "\n".join(f"• {p.get('title')} ({p.get('area')}) — AED {p.get('price')}" for p in properties)
    time_line = f"\nPreferred time: {preferred_time}" if preferred_time else ""
    text_body = (
        f"Hi {customer_name or 'there'},\n\n"
        f"Here is your viewing schedule link from {biz}:\n{link_url}\n\n"
        f"Selected properties:\n{prop_lines}{time_line}\n\n"
        f"Our team will confirm your appointment shortly."
    )
    html_props = "".join(
        f"<li><strong>{p.get('title')}</strong> — {p.get('area')} (AED {p.get('price')})</li>"
        for p in properties
    )
    html_body = (
        f"<p>Hi {customer_name or 'there'},</p>"
        f"<p>Here is your viewing schedule from <strong>{biz}</strong>:</p>"
        f"<ul>{html_props}</ul>"
        f"<p><a href='{link_url}' style='display:inline-block;padding:10px 18px;background:#0176d3;color:#fff;text-decoration:none;border-radius:8px;font-weight:bold'>View &amp; Confirm Schedule</a></p>"
        f"<p style='color:#687b91;font-size:12px'>Our team will confirm your appointment shortly.</p>"
    )

    results: list[dict[str, Any]] = []
    ch_norm = str(channel or "both").lower()
    if ch_norm in {"whatsapp", "both"}:
        results.append(_send_whatsapp(tenant, phone or "", text_body))
    if ch_norm in {"email", "both"}:
        results.append(_send_email(tenant, email or "", f"{biz} — Your Property Viewing Schedule", text_body, html_body))

    overall = "SENT" if any(r["status"] == "SENT" for r in results) else (results[0]["status"] if results else "CREATED")
    with tenant_conn(tenant) as conn:
        conn.execute(
            "UPDATE viewing_share_links SET delivery_status=%s, delivery_detail=%s, updated_at=NOW() WHERE token=%s",
            (overall, json.dumps(results), token),
        )
    return results
