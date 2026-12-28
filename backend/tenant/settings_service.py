from __future__ import annotations

import json
from typing import Any

from backend.core.db import master_conn
from backend.tenant.service import tenant_conn

DEFAULT_WORKSPACE_SETTINGS = {
    "calling_window_start": "09:00",
    "calling_window_end": "18:00",
    "default_language": "en",
    "bilingual_arabic_enabled": True,
    "dncr_check_required": True,
    "auto_create_lead_from_brain": True,
    "notify_on_viewing_request": True,
    "notify_on_new_lead": True,
    "notification_email": "",
    "brand_accent_color": "#0176d3",
}


def get_workspace_settings(tenant: dict[str, Any]) -> dict[str, Any]:
    prefs = dict(DEFAULT_WORKSPACE_SETTINGS)
    with tenant_conn(tenant) as conn:
        rows = conn.execute("SELECT key, value_json FROM tenant_settings").fetchall()
        for row in rows:
            if row["key"] == "workspace_preferences" and isinstance(row["value_json"], dict):
                prefs.update(row["value_json"])

    profile = {
        "business_name": tenant.get("business_name") or "",
        "slug": tenant.get("slug") or "",
        "logo_url": tenant.get("logo_url") or "",
        "industry_code": tenant.get("industry_code") or "real_estate",
        "company_email": tenant.get("company_email") or "",
        "company_phone": tenant.get("company_phone") or "",
        "country": tenant.get("country") or "UAE",
        "city": tenant.get("city") or "Dubai",
        "timezone": tenant.get("timezone") or "Asia/Dubai",
    }
    return {"profile": profile, "preferences": prefs}


def save_workspace_settings(tenant: dict[str, Any], actor_id: str, data: dict[str, Any]) -> dict[str, Any]:
    profile_in = data.get("profile") if isinstance(data.get("profile"), dict) else {}
    prefs_in = data.get("preferences") if isinstance(data.get("preferences"), dict) else {}

    business_name = str(profile_in.get("business_name") or tenant.get("business_name") or "").strip()[:200]
    if not business_name:
        raise ValueError("Business name is required.")
    company_email = str(profile_in.get("company_email") or "").strip()[:255] or None
    company_phone = str(profile_in.get("company_phone") or "").strip()[:60] or None
    country = str(profile_in.get("country") or "UAE").strip()[:100]
    city = str(profile_in.get("city") or "Dubai").strip()[:100]
    timezone = str(profile_in.get("timezone") or "Asia/Dubai").strip()[:100]

    with master_conn() as conn:
        conn.execute(
            """
            UPDATE platform_tenants
            SET business_name=%s, company_email=%s, company_phone=%s,
                country=%s, city=%s, timezone=%s, updated_at=NOW()
            WHERE id=%s
            """,
            (business_name, company_email, company_phone, country, city, timezone, tenant["id"]),
        )

    clean_prefs = dict(DEFAULT_WORKSPACE_SETTINGS)
    for k, default_val in DEFAULT_WORKSPACE_SETTINGS.items():
        if k in prefs_in:
            if isinstance(default_val, bool):
                clean_prefs[k] = bool(prefs_in[k])
            else:
                clean_prefs[k] = str(prefs_in[k] or "").strip()[:200]

    with tenant_conn(tenant) as conn:
        conn.execute(
            """
            INSERT INTO tenant_settings(key, value_json, updated_at)
            VALUES('workspace_preferences', %s::jsonb, NOW())
            ON CONFLICT(key) DO UPDATE SET value_json=EXCLUDED.value_json, updated_at=NOW()
            """,
            (json.dumps(clean_prefs),),
        )
        conn.execute(
            "INSERT INTO tenant_audit_logs(user_id, action, details) VALUES(%s, 'WORKSPACE_SETTINGS_UPDATED', %s::jsonb)",
            (actor_id, json.dumps({"business_name": business_name, "timezone": timezone})),
        )

    updated_tenant = dict(tenant)
    updated_tenant.update(
        {
            "business_name": business_name,
            "company_email": company_email,
            "company_phone": company_phone,
            "country": country,
            "city": city,
            "timezone": timezone,
        }
    )
    return get_workspace_settings(updated_tenant)


def list_notifications(tenant: dict[str, Any]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    slug = tenant.get("slug") or ""
    with tenant_conn(tenant) as conn:
        # 1. Pending Brain viewing requests
        has_req = conn.execute("SELECT to_regclass('public.brain_agent_requests') AS t").fetchone()
        if has_req and has_req["t"]:
            reqs = conn.execute(
                """
                SELECT r.id, r.request_type, r.preferred_time_text, r.status, r.created_at,
                       l.full_name AS lead_name, p.title AS property_title
                FROM brain_agent_requests r
                LEFT JOIN leads l ON l.id = r.lead_id
                LEFT JOIN properties p ON p.id = r.property_id
                WHERE UPPER(COALESCE(r.status, 'PENDING')) IN ('PENDING', 'OPEN', 'NEW')
                ORDER BY r.created_at DESC
                LIMIT 10
                """
            ).fetchall()
            for r in reqs:
                items.append(
                    {
                        "id": f"req-{r['id']}",
                        "type": "VIEWING_REQUEST",
                        "title": f"Viewing request: {r['lead_name'] or 'Website visitor'}",
                        "detail": f"{r['property_title'] or 'Property'} · {r['preferred_time_text'] or 'Needs confirmation'}",
                        "href": f"/t/{slug}/viewings",
                        "created_at": r["created_at"],
                    }
                )

        # 2. Campaigns awaiting approval
        has_camp = conn.execute("SELECT to_regclass('public.campaigns') AS t").fetchone()
        if has_camp and has_camp["t"]:
            camps = conn.execute(
                """
                SELECT id, name, channel, created_at
                FROM campaigns
                WHERE status='PENDING_APPROVAL' AND COALESCE(is_demo, FALSE)=FALSE
                ORDER BY created_at DESC
                LIMIT 5
                """
            ).fetchall()
            for c in camps:
                items.append(
                    {
                        "id": f"camp-{c['id']}",
                        "type": "CAMPAIGN_APPROVAL",
                        "title": f"Campaign awaiting approval: {c['name']}",
                        "detail": f"Channel: {c['channel']}",
                        "href": f"/t/{slug}/campaigns",
                        "created_at": c["created_at"],
                    }
                )

        # 3. Recent new leads (last 7 days)
        leads = conn.execute(
            """
            SELECT id, full_name, phone, created_at
            FROM leads
            WHERE status='ACTIVE' AND created_at >= NOW() - INTERVAL '7 days'
            ORDER BY created_at DESC
            LIMIT 5
            """
        ).fetchall()
        for l in leads:
            items.append(
                {
                    "id": f"lead-{l['id']}",
                    "type": "NEW_LEAD",
                    "title": f"New lead: {l['full_name'] or 'Unnamed'}",
                    "detail": f"{l['phone'] or 'No phone'} · Recent CRM lead",
                    "href": f"/t/{slug}/leads",
                    "created_at": l["created_at"],
                }
            )

    items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return {"unread_count": len(items), "items": items[:15]}
