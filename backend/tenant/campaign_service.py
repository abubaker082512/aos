from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from datetime import datetime
from typing import Any
from uuid import UUID

from backend.tenant import lead_import_service
from backend.tenant.service import tenant_conn

CHANNELS = {"WHATSAPP", "AI_CALL"}
LEAD_CHANNEL_CONSENT = {"WHATSAPP": "WHATSAPP", "AI_CALL": "MARKETING_CALL"}
TRANSITIONS = {
    "SUBMIT": ("DRAFT", "PENDING_APPROVAL"),
    "APPROVE": ("PENDING_APPROVAL", "APPROVED"),
    "REJECT": ("PENDING_APPROVAL", "REJECTED"),
    "PAUSE": ("RUNNING", "PAUSED"),
    "RESUME": ("PAUSED", "RUNNING"),
    "STOP": (("APPROVED", "SCHEDULED", "RUNNING", "PAUSED"), "CANCELLED"),
}


def _uuid(value: Any, field: str) -> str | None:
    if value in (None, ""):
        return None
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"{field} is invalid.")


def _money(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Budget must be a valid amount.")
    if not amount.is_finite() or amount < 0:
        raise ValueError("Budget must be zero or greater.")
    return amount


def _truthy(value: Any) -> bool:
    return value is True or str(value or "").strip().lower() in {"true", "yes", "1"}


def _lead_filters(data: dict[str, Any]) -> dict[str, Any]:
    filters: dict[str, Any] = {}
    limits = {"stage_code": 40, "purpose": 20, "preferred_area": 160,
              "property_type": 80, "assigned_to": 36}
    for key, limit in limits.items():
        raw = data.get(key)
        values = raw if isinstance(raw, list) else [raw]
        clean = list(dict.fromkeys(str(value).strip()[:limit] for value in values if value not in (None, "") and str(value).strip()))
        if clean:
            filters[key] = clean
    for key in ("stage_code", "purpose"):
        if filters.get(key):
            filters[key] = [value.upper() for value in filters[key]]
    if any(value not in {"SALE", "RENT"} for value in filters.get("purpose", [])):
        raise ValueError("Purpose must be Buy or Rent.")
    if filters.get("assigned_to"):
        filters["assigned_to"] = [_uuid(value, "Assigned agent") for value in filters["assigned_to"]]
    if data.get("lead_ids"):
        raw_ids = data["lead_ids"] if isinstance(data["lead_ids"], list) else [data["lead_ids"]]
        if len(raw_ids) > 10000:
            raise ValueError("Select no more than 10,000 leads for one audience.")
        filters["lead_ids"] = list(dict.fromkeys(_uuid(value, "Lead") for value in raw_ids if value))
    for key, limit in {"q": 100}.items():
        value = str(data.get(key) or "").strip()
        if value:
            filters[key] = value[:limit]
    return filters


def lead_audience_options(tenant: dict[str, Any]) -> dict[str, Any]:
    if tenant.get("industry_code") != "real_estate":
        raise ValueError("Lead-based audiences are available for Real Estate workspaces.")
    with tenant_conn(tenant) as conn:
        return {
            "stages": list(conn.execute("SELECT code,name FROM pipeline_stages ORDER BY display_order").fetchall()),
            "areas": list(conn.execute("SELECT DISTINCT preferred_area AS value FROM leads WHERE status='ACTIVE' AND NULLIF(BTRIM(preferred_area),'') IS NOT NULL ORDER BY value LIMIT 200").fetchall()),
            "property_types": list(conn.execute("SELECT DISTINCT property_type AS value FROM leads WHERE status='ACTIVE' AND NULLIF(BTRIM(property_type),'') IS NOT NULL ORDER BY value LIMIT 200").fetchall()),
            "agents": list(conn.execute("""SELECT u.id,u.full_name FROM tenant_users u LEFT JOIN roles r ON r.id=u.role_id
                WHERE u.status='ACTIVE' AND COALESCE(r.code,u.role)='AGENT' ORDER BY u.full_name""").fetchall()),
        }


def preview_lead_audience(tenant: dict[str, Any], filters: dict[str, Any], channel: str,
                          *, limit: int = 200, offset: int = 0) -> dict[str, Any]:
    if tenant.get("industry_code") != "real_estate":
        raise ValueError("Lead-based audiences are available for Real Estate workspaces.")
    channel = str(channel or "").upper()
    if channel not in CHANNELS:
        raise ValueError("Choose WhatsApp or AI calling to check contact permissions.")
    clean = _lead_filters(filters)
    clauses = [
        "l.status='ACTIVE'",
        "l.phone ~ '^[+()0-9 .-]+$'",
        "length(regexp_replace(COALESCE(l.phone,''),'[^0-9]','','g')) BETWEEN 7 AND 20",
    ]
    params: list[Any] = []
    for field, column in (("stage_code", "l.stage_code"), ("purpose", "l.purpose"), ("assigned_to", "l.assigned_to")):
        if clean.get(field):
            values = clean[field]
            clauses.append(f"{column} IN ({','.join(['%s'] * len(values))})")
            params.extend(values)
    if clean.get("lead_ids"):
        values = clean["lead_ids"]
        clauses.append(f"l.id IN ({','.join(['%s'] * len(values))})")
        params.extend(values)
    for field, column in (("preferred_area", "l.preferred_area"), ("property_type", "l.property_type")):
        if clean.get(field):
            values = clean[field]
            clauses.append(f"LOWER({column}) IN ({','.join(['%s'] * len(values))})")
            params.extend(value.lower() for value in values)
    if clean.get("q"):
        clauses.append("(l.full_name ILIKE %s OR COALESCE(l.phone,'') ILIKE %s OR COALESCE(l.email,'') ILIKE %s)")
        params.extend([f"%{clean['q']}%"] * 3)
    where = " AND ".join(clauses)
    consent_channel = LEAD_CHANNEL_CONSENT[channel]
    suppression_sql = """EXISTS(SELECT 1 FROM call_suppressions cs
        WHERE cs.phone_normalized=regexp_replace(COALESCE(l.phone,''),'[^0-9]','','g'))""" if channel == "AI_CALL" else "FALSE"
    joins = """FROM leads l
        LEFT JOIN lead_marketing_consents mc ON mc.lead_id=l.id AND mc.channel=%s"""
    eligibility = f"""CASE
        WHEN {suppression_sql} THEN 'OPTED_OUT'
        WHEN mc.revoked_at IS NOT NULL THEN 'OPTED_OUT'
        WHEN NULLIF(BTRIM(l.phone),'') IS NULL THEN 'SKIPPED'
        WHEN mc.lead_id IS NULL OR mc.consent_given IS NOT TRUE OR mc.consent_at IS NULL OR NULLIF(BTRIM(mc.consent_source),'') IS NULL THEN 'SKIPPED'
        ELSE 'ELIGIBLE' END"""
    reason = f"""CASE
        WHEN {suppression_sql} THEN 'Phone is on the workspace do-not-call list'
        WHEN mc.revoked_at IS NOT NULL THEN 'Marketing permission was revoked'
        WHEN NULLIF(BTRIM(l.phone),'') IS NULL THEN 'Missing phone number'
        WHEN mc.lead_id IS NULL OR mc.consent_given IS NOT TRUE OR mc.consent_at IS NULL OR NULLIF(BTRIM(mc.consent_source),'') IS NULL THEN 'No complete channel-specific consent evidence'
        ELSE NULL END"""
    with tenant_conn(tenant) as conn:
        totals = conn.execute(f"""SELECT COUNT(*)::int AS count,
            COUNT(*) FILTER(WHERE ({eligibility})='ELIGIBLE')::int AS eligible_count,
            COUNT(*) FILTER(WHERE ({eligibility})='SKIPPED')::int AS skipped_count,
            COUNT(*) FILTER(WHERE ({eligibility})='OPTED_OUT')::int AS opted_out_count
            {joins} WHERE {where}""", (consent_channel, *params)).fetchone()
        rows = conn.execute(f"""
            SELECT l.id,l.full_name,l.phone,l.email,l.stage_code,s.name AS stage_name,
                   l.purpose,l.preferred_area,l.property_type,l.bedrooms,l.assigned_to,
                   u.full_name AS assigned_to_name,mc.consent_given,mc.consent_at,
                   mc.consent_source,mc.revoked_at,
                   {eligibility} AS eligibility,{reason} AS eligibility_reason
            {joins}
            LEFT JOIN pipeline_stages s ON s.code=l.stage_code
            LEFT JOIN tenant_users u ON u.id=l.assigned_to
            WHERE {where}
            ORDER BY l.updated_at DESC,l.created_at DESC
            LIMIT %s OFFSET %s
        """, (consent_channel, *params, max(1, min(int(limit or 200), 10000)), max(0, int(offset or 0)))).fetchall()
    return {"count": totals["count"], "eligible_count": totals["eligible_count"],
            "skipped_count": totals["skipped_count"], "opted_out_count": totals["opted_out_count"],
            "items": list(rows), "filters": clean, "channel": channel}


def create_lead_audience(tenant: dict[str, Any], actor_id: str, data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name") or "").strip()[:160]
    if not name:
        raise ValueError("Audience name is required.")
    filters = _lead_filters(data.get("filters") or data)
    selected_ids = data.get("selected_lead_ids") or []
    if not isinstance(selected_ids, list):
        raise ValueError("Selected leads must be a list.")
    if not selected_ids:
        raise ValueError("Select at least one matching lead for the audience.")
    if len(selected_ids) > 10000:
        raise ValueError("Select no more than 10,000 leads for one audience.")
    filters["lead_ids"] = list(dict.fromkeys(_uuid(value, "Lead") for value in selected_ids if value))
    if not filters["lead_ids"]:
        raise ValueError("Select at least one matching lead for the audience.")
    preview = preview_lead_audience(tenant, filters, str(data.get("channel") or ""), limit=10000)
    if preview["count"] != len(filters["lead_ids"]):
        raise ValueError("One or more selected leads no longer match the active audience filters. Preview again before saving.")
    with tenant_conn(tenant) as conn:
        row = conn.execute("""INSERT INTO campaign_audiences(name,description,source,filter_conditions,created_by)
            VALUES(%s,%s,'LEADS',%s::jsonb,%s) RETURNING id""",
            (name, "Saved Lead filters and selected matching contacts.", json.dumps(filters), actor_id)).fetchone()
        audience_id = row["id"]
        conn.execute("""INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'CAMPAIGN_LEAD_AUDIENCE_CREATED',%s::jsonb)""",
            (actor_id, json.dumps({"audience_id": str(audience_id), "filters": filters, "preview_count": preview["count"]})))
    return {"id": audience_id, "name": name, "source": "LEADS", "filter_conditions": filters,
            "preview_count": preview["count"], "eligible_count": preview["eligible_count"]}


def record_lead_marketing_consent(tenant: dict[str, Any], actor_id: str,
                                  lead_id: str, data: dict[str, Any]) -> dict[str, Any]:
    lead_id = _uuid(lead_id, "Lead")
    channel = str(data.get("channel") or "").strip().upper()
    if channel not in {"WHATSAPP", "SMS", "EMAIL", "MARKETING_CALL"}:
        raise ValueError("Choose WhatsApp, SMS, email or marketing calls.")
    if data.get("consent_given") not in (True, False, "true", "false"):
        raise ValueError("Choose whether permission is granted or withdrawn.")
    consent_given = _truthy(data.get("consent_given"))
    source = str(data.get("consent_source") or "").strip()[:240] or None
    consent_at = None
    if consent_given:
        if not source:
            raise ValueError("A permission source is required before recording consent.")
        raw_date = str(data.get("consent_at") or "").strip()
        if not raw_date:
            raise ValueError("A consent date and time are required.")
        try:
            consent_at = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("Consent date and time must be a valid ISO date/time.")
    reason = str(data.get("revoked_reason") or "").strip()[:240] or None
    with tenant_conn(tenant) as conn:
        if not conn.execute("SELECT 1 FROM leads WHERE id=%s", (lead_id,)).fetchone():
            raise ValueError("Lead not found.")
        row = conn.execute("""INSERT INTO lead_marketing_consents
            (lead_id,channel,consent_given,consent_at,consent_source,revoked_at,revoked_reason,updated_at)
            VALUES(%s,%s,%s,%s,%s,CASE WHEN %s THEN NULL ELSE NOW() END,%s,NOW())
            ON CONFLICT(lead_id,channel) DO UPDATE SET
                consent_given=EXCLUDED.consent_given,consent_at=EXCLUDED.consent_at,
                consent_source=EXCLUDED.consent_source,revoked_at=EXCLUDED.revoked_at,
                revoked_reason=EXCLUDED.revoked_reason,updated_at=NOW()
            RETURNING lead_id,channel,consent_given,consent_at,consent_source,revoked_at""",
            (lead_id, channel, consent_given, consent_at, source, consent_given, reason)).fetchone()
        conn.execute("""INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'LEAD_MARKETING_CONSENT_UPDATED',%s::jsonb)""",
            (actor_id, json.dumps({"lead_id": lead_id, "channel": channel,
             "consent_given": consent_given, "consent_source": source,
             "consent_at": consent_at.isoformat() if consent_at else None,
             "revoked_reason": reason})))
    return dict(row)


def dashboard(tenant: dict[str, Any]) -> dict[str, Any]:
    with tenant_conn(tenant) as conn:
        rows = conn.execute("""
            SELECT status, COUNT(*)::int AS count,
                   COALESCE(SUM(actual_cost),0)::float AS actual_cost
            FROM campaigns WHERE NOT is_demo GROUP BY status
        """).fetchall()
        stats = {"total": 0, "active": 0, "scheduled": 0, "completed": 0,
                 "pending_approval": 0, "messages_sent": 0, "calls_made": 0,
                 "leads_generated": 0, "actual_cost": 0}
        for row in rows:
            status = row["status"].lower()
            stats["total"] += row["count"]
            stats["actual_cost"] += row["actual_cost"]
            if status in ("running", "paused"):
                stats["active"] += row["count"]
            if status == "scheduled":
                stats["scheduled"] += row["count"]
            if status == "completed":
                stats["completed"] += row["count"]
            if status == "pending_approval":
                stats["pending_approval"] += row["count"]
        return stats


def list_campaigns(tenant: dict[str, Any], q: str | None = None,
                   status: str | None = None, channel: str | None = None) -> list[dict[str, Any]]:
    clauses, params = ["c.is_demo IS NOT TRUE"], []
    if q:
        clauses.append("(c.name ILIKE %s OR COALESCE(c.objective,'') ILIKE %s)")
        params.extend([f"%{q[:100]}%", f"%{q[:100]}%"])
    if status:
        clauses.append("c.status=%s")
        params.append(status.upper())
    if channel:
        clauses.append("c.channel=%s")
        params.append(channel.upper())
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with tenant_conn(tenant) as conn:
        return list(conn.execute(f"""
            SELECT c.id,c.name,c.objective,c.channel,c.status,c.is_demo,c.timezone,c.scheduled_at,
                   c.budget_limit,c.actual_cost,c.created_at,
                   (SELECT full_name FROM tenant_users WHERE id=c.created_by) AS created_by_name,
                   (SELECT details->>'reason' FROM campaign_events
                    WHERE campaign_id=c.id AND event_type='CAMPAIGN_REJECT'
                    ORDER BY created_at DESC LIMIT 1) AS rejection_reason,
                   COALESCE((SELECT string_agg(selected.name, ', ' ORDER BY selected.name)
                       FROM campaign_events ce
                       CROSS JOIN LATERAL jsonb_array_elements_text(ce.details->'audience_ids') ids(id)
                       JOIN campaign_audiences selected ON selected.id=ids.id::uuid
                       WHERE ce.campaign_id=c.id AND ce.event_type='CAMPAIGN_CREATED'),a.name) AS audience_name,
                   COUNT(r.id)::int AS recipient_count,
                   COUNT(r.id) FILTER(WHERE r.eligibility='ELIGIBLE')::int AS eligible_count,
                   COUNT(r.id) FILTER(WHERE r.eligibility='SKIPPED')::int AS skipped_count,
                   COUNT(r.id) FILTER(WHERE r.eligibility='OPTED_OUT')::int AS opted_out_count
            FROM campaigns c LEFT JOIN campaign_audiences a ON a.id=c.audience_id
            LEFT JOIN campaign_recipients r ON r.campaign_id=c.id
            {where}
            GROUP BY c.id,a.name ORDER BY c.created_at DESC
        """, params).fetchall())


def create_campaign(tenant: dict[str, Any], actor_id: str, data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name") or "").strip()[:180]
    channel = str(data.get("channel") or "").upper()
    content = str(data.get("content") or "").strip()
    if not name:
        raise ValueError("Campaign name is required.")
    if channel not in CHANNELS:
        raise ValueError("Select WhatsApp or AI calling.")
    if not content:
        raise ValueError("Message or call script is required.")
    raw_audience_ids = data.get("audience_ids") or ([data.get("audience_id")] if data.get("audience_id") else [])
    if not isinstance(raw_audience_ids, list):
        raw_audience_ids = [raw_audience_ids]
    audience_ids = list(dict.fromkeys(value for value in (_uuid(item, "Audience") for item in raw_audience_ids) if value))
    if not audience_ids:
        raise ValueError("Choose an audience before saving the campaign.")
    audience_id = audience_ids[0] if audience_ids else None
    agent_id = _uuid(data.get("agent_id"), "Agent")
    budget = _money(data.get("budget_limit"))
    daily_limit = data.get("daily_limit")
    try:
        daily_limit = int(daily_limit) if daily_limit not in (None, "") else None
    except (ValueError, TypeError):
        raise ValueError("Daily limit must be a whole number.")
    if daily_limit is not None and daily_limit <= 0:
        raise ValueError("Daily limit must be greater than zero.")
    timezone = str(data.get("timezone") or "UTC").strip()[:80]
    scheduled_at = data.get("scheduled_at") or None
    objective = str(data.get("objective") or "").strip()[:500] or None

    with tenant_conn(tenant) as conn:
        audience_rows = []
        if audience_ids:
            audience_rows = conn.execute(
                f"SELECT id,source,filter_conditions FROM campaign_audiences WHERE id IN ({','.join(['%s'] * len(audience_ids))})",
                audience_ids,
            ).fetchall()
            if len(audience_rows) != len(audience_ids):
                raise ValueError("One or more selected audiences could not be found.")
            by_id = {str(row["id"]): row for row in audience_rows}
            audience_rows = [by_id[item] for item in audience_ids]
        if agent_id and not conn.execute("SELECT 1 FROM tenant_users WHERE id=%s AND status='ACTIVE'", (agent_id,)).fetchone():
            raise ValueError("Assigned agent is not active in this workspace.")
        campaign = conn.execute("""
            INSERT INTO campaigns(name,objective,channel,audience_id,agent_id,content,timezone,
                                  scheduled_at,budget_limit,daily_limit,created_by)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
        """, (name, objective, channel, audience_id, agent_id, content, timezone,
              scheduled_at, budget, daily_limit, actor_id)).fetchone()
        cid = campaign["id"]
        seen_leads, seen_contacts = set(), set()
        for audience in audience_rows:
            if audience["source"] == "LEADS":
                preview = preview_lead_audience(tenant, audience["filter_conditions"], channel, limit=10000)
                if preview["count"] > 10000:
                    raise ValueError("A selected audience has more than 10,000 matching leads. Narrow its filters before creating a campaign.")
                for lead in preview["items"]:
                    if str(lead["id"]) in seen_leads:
                        continue
                    seen_leads.add(str(lead["id"]))
                    recipient = conn.execute("""
                        INSERT INTO campaign_recipients(campaign_id,lead_id,full_name,address,eligibility,eligibility_reason)
                        VALUES(%s,%s,%s,%s,%s,%s) RETURNING id
                    """, (cid, lead["id"], lead["full_name"], lead["phone"], lead["eligibility"], lead["eligibility_reason"])).fetchone()
                    conn.execute("""INSERT INTO campaign_events(campaign_id,recipient_id,actor_user_id,event_type,details)
                        VALUES(%s,%s,%s,'ELIGIBILITY_CHECKED',%s::jsonb)""",
                        (cid, recipient["id"], actor_id, json.dumps({"lead_id": str(lead["id"]),
                         "eligible": lead["eligibility"] == "ELIGIBLE", "reason": lead["eligibility_reason"]})))
            else:
                consent_col = "whatsapp_consent" if channel == "WHATSAPP" else "calling_consent"
                address_col = "phone"
                rows = conn.execute(f"""
                    SELECT id,full_name,{address_col} AS address,suppressed,{consent_col} AS consent,
                           {consent_col}_at AS consent_at
                    FROM campaign_audience_contacts WHERE audience_id=%s ORDER BY created_at
                """, (audience["id"],)).fetchall()
                for contact in rows:
                    if str(contact["id"]) in seen_contacts:
                        continue
                    seen_contacts.add(str(contact["id"]))
                    eligible = bool(contact["consent"] and contact["consent_at"] and not contact["suppressed"] and contact["address"])
                    reason = None if eligible else (
                        "Suppressed / opted out" if contact["suppressed"] else
                        "Missing channel-specific consent" if not contact["consent"] or not contact["consent_at"] else
                        "Missing phone number"
                    )
                    recipient = conn.execute("""
                        INSERT INTO campaign_recipients(campaign_id,contact_id,full_name,address,eligibility,eligibility_reason)
                        VALUES(%s,%s,%s,%s,%s,%s) RETURNING id
                    """, (cid, contact["id"], contact["full_name"], contact["address"],
                          "ELIGIBLE" if eligible else ("OPTED_OUT" if contact["suppressed"] else "SKIPPED"), reason)).fetchone()
                    conn.execute("""INSERT INTO campaign_events(campaign_id,recipient_id,actor_user_id,event_type,details)
                        VALUES(%s,%s,%s,'ELIGIBILITY_CHECKED',%s::jsonb)""",
                        (cid, recipient["id"], actor_id, json.dumps({"eligible": eligible, "reason": reason})))
        conn.execute("""INSERT INTO campaign_events(campaign_id,actor_user_id,event_type,details)
            VALUES(%s,%s,'CAMPAIGN_CREATED',%s::jsonb)""",
            (cid, actor_id, json.dumps({"channel": channel, "audience_id": audience_id, "audience_ids": audience_ids})))
        conn.execute("""INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'CAMPAIGN_CREATED',%s::jsonb)""",
            (actor_id, json.dumps({"campaign_id": str(cid), "channel": channel})))
    return get_campaign(tenant, str(cid))


def audience_source(tenant: dict[str, Any], audience_id: str | None) -> str | None:
    if not audience_id:
        return None
    try:
        audience_id = _uuid(audience_id, "Audience")
    except ValueError:
        return None
    with tenant_conn(tenant) as conn:
        row = conn.execute("SELECT source FROM campaign_audiences WHERE id=%s", (audience_id,)).fetchone()
        return row["source"] if row else None


def audience_contacts(tenant: dict[str, Any], audience_id: str) -> dict[str, Any] | None:
    audience_id = _uuid(audience_id, "Audience")
    with tenant_conn(tenant) as conn:
        audience = conn.execute(
            "SELECT id,name,source,filter_conditions FROM campaign_audiences WHERE id=%s AND is_demo IS NOT TRUE",
            (audience_id,),
        ).fetchone()
        if not audience:
            return None
        audience = dict(audience)
        if audience["source"] != "LEADS":
            rows = conn.execute("""SELECT full_name,phone,email,
                CASE WHEN suppressed THEN 'OPTED_OUT'
                     WHEN whatsapp_consent AND whatsapp_consent_at IS NOT NULL AND phone IS NOT NULL THEN 'ELIGIBLE'
                     ELSE 'SKIPPED' END AS whatsapp_eligibility,
                CASE WHEN suppressed THEN 'OPTED_OUT'
                     WHEN calling_consent AND calling_consent_at IS NOT NULL AND phone IS NOT NULL THEN 'ELIGIBLE'
                     ELSE 'SKIPPED' END AS calling_eligibility
                FROM campaign_audience_contacts WHERE audience_id=%s ORDER BY created_at""", (audience_id,)).fetchall()
            items = [dict(row) for row in rows]
    if audience["source"] == "LEADS":
        filters = audience["filter_conditions"] or {}
        whatsapp = preview_lead_audience(tenant, filters, "WHATSAPP", limit=10000)
        calling = preview_lead_audience(tenant, filters, "AI_CALL", limit=10000)
        by_id = {str(row["id"]): dict(row) for row in whatsapp["items"]}
        for row in calling["items"]:
            item = by_id.setdefault(str(row["id"]), dict(row))
            item["calling_eligibility"] = row["eligibility"]
            item["calling_eligibility_reason"] = row["eligibility_reason"]
        for item in by_id.values():
            item.setdefault("calling_eligibility", "SKIPPED")
            item.setdefault("calling_eligibility_reason", "No matching active lead with a valid phone number")
            item["whatsapp_eligibility"] = item.get("eligibility", "SKIPPED")
        items = list(by_id.values())
    return {"audience": {"id": str(audience["id"]), "name": audience["name"], "source": audience["source"]},
            "items": items}


def delete_audience(tenant: dict[str, Any], audience_id: str, actor_id: str) -> dict[str, Any] | None:
    audience_id = _uuid(audience_id, "Audience")
    with tenant_conn(tenant) as conn:
        audience = conn.execute(
            "SELECT id,name,is_demo FROM campaign_audiences WHERE id=%s FOR UPDATE", (audience_id,)
        ).fetchone()
        if not audience or audience["is_demo"]:
            return None
        conn.execute("DELETE FROM campaign_audiences WHERE id=%s", (audience_id,))
        details = {"audience_id": str(audience["id"]), "name": audience["name"]}
        conn.execute("""INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'CAMPAIGN_AUDIENCE_DELETED',%s::jsonb)""", (actor_id, json.dumps(details)))
    return {"id": str(audience["id"]), "name": audience["name"]}


def get_campaign(tenant: dict[str, Any], campaign_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute("""
            SELECT c.*,(SELECT full_name FROM tenant_users WHERE id=c.created_by) AS created_by_name,
                COALESCE((SELECT string_agg(selected.name, ', ' ORDER BY selected.name)
                    FROM campaign_events ce
                    CROSS JOIN LATERAL jsonb_array_elements_text(ce.details->'audience_ids') ids(id)
                    JOIN campaign_audiences selected ON selected.id=ids.id::uuid
                    WHERE ce.campaign_id=c.id AND ce.event_type='CAMPAIGN_CREATED'),a.name) AS audience_name,
                a.source AS audience_source,
                (SELECT details->>'reason' FROM campaign_events
                 WHERE campaign_id=c.id AND event_type='CAMPAIGN_REJECT'
                 ORDER BY created_at DESC LIMIT 1) AS rejection_reason,
                COUNT(r.id)::int AS recipient_count,
                COUNT(r.id) FILTER(WHERE r.eligibility='ELIGIBLE')::int AS eligible_count,
                COUNT(r.id) FILTER(WHERE r.eligibility='SKIPPED')::int AS skipped_count,
                COUNT(r.id) FILTER(WHERE r.eligibility='OPTED_OUT')::int AS opted_out_count
            FROM campaigns c LEFT JOIN campaign_audiences a ON a.id=c.audience_id
            LEFT JOIN campaign_recipients r ON r.campaign_id=c.id
            WHERE c.id=%s GROUP BY c.id,a.name,a.source
        """, (campaign_id,)).fetchone()
        return dict(row) if row else None


def transition(tenant: dict[str, Any], campaign_id: str, actor_id: str, action: str,
               details: dict[str, Any] | None = None) -> dict[str, Any]:
    action = action.upper()
    details = details if isinstance(details, dict) else {}
    if action not in TRANSITIONS:
        raise ValueError("Unsupported campaign action.")
    allowed, target = TRANSITIONS[action]
    rejection_reason = str(details.get("reason") or "").strip()[:1000]
    if action == "REJECT" and not rejection_reason:
        raise ValueError("Provide a reason when disapproving a campaign.")
    with tenant_conn(tenant) as conn:
        current = conn.execute("SELECT status,audience_id,budget_limit,daily_limit,created_by FROM campaigns WHERE id=%s FOR UPDATE", (campaign_id,)).fetchone()
        if not current:
            raise ValueError("Campaign not found.")
        allowed_states = (allowed,) if isinstance(allowed, str) else allowed
        if current["status"] not in allowed_states:
            raise ValueError(f"Cannot {action.lower()} a campaign in {current['status'].lower()} state.")
        if action in {"APPROVE", "REJECT"} and str(current["created_by"]) == str(actor_id):
            raise ValueError("A Manager cannot approve or disapprove their own campaign request.")
        if action == "APPROVE":
            # Approval authorizes review by the future executor; no channel dispatch is performed here.
            conn.execute("UPDATE campaigns SET status=%s,approved_by=%s,approved_at=NOW(),updated_at=NOW() WHERE id=%s",
                         (target, actor_id, campaign_id))
        else:
            conn.execute("UPDATE campaigns SET status=%s,updated_at=NOW() WHERE id=%s", (target, campaign_id))
        conn.execute("""INSERT INTO campaign_events(campaign_id,actor_user_id,event_type,details)
            VALUES(%s,%s,%s,%s::jsonb)""", (campaign_id, actor_id, f"CAMPAIGN_{action}", json.dumps({
                "from": current["status"], "to": target,
                **({"reason": rejection_reason} if action == "REJECT" else {}),
            })))
        conn.execute("""INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,%s,%s::jsonb)""", (actor_id, f"CAMPAIGN_{action}", json.dumps({
                "campaign_id": campaign_id, "from": current["status"], "to": target,
                **({"reason": rejection_reason} if action == "REJECT" else {}),
            })))
    return get_campaign(tenant, campaign_id)


def list_audiences(tenant: dict[str, Any]) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        rows = list(conn.execute("""
            SELECT a.id,a.name,a.description,a.is_demo,a.source,a.filter_conditions,a.created_at,COUNT(c.id)::int AS contacts,
                COUNT(c.id) FILTER(WHERE c.whatsapp_consent AND c.whatsapp_consent_at IS NOT NULL AND NOT c.suppressed)::int AS whatsapp_eligible,
                COUNT(c.id) FILTER(WHERE c.calling_consent AND c.calling_consent_at IS NOT NULL AND NOT c.suppressed)::int AS calling_eligible
            FROM campaign_audiences a LEFT JOIN campaign_audience_contacts c ON c.audience_id=a.id
            WHERE a.is_demo IS NOT TRUE
            GROUP BY a.id ORDER BY a.created_at DESC
        """).fetchall())
    result = []
    for row in rows:
        item = dict(row)
        if item["source"] == "LEADS":
            wa = preview_lead_audience(tenant, item["filter_conditions"], "WHATSAPP", limit=1)
            calls = preview_lead_audience(tenant, item["filter_conditions"], "AI_CALL", limit=1)
            item["contacts"] = wa["count"]
            item["whatsapp_eligible"] = wa["eligible_count"]
            item["calling_eligible"] = calls["eligible_count"]
        result.append(item)
    return result


def create_audience(tenant: dict[str, Any], actor_id: str, data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name") or "").strip()[:160]
    contacts = data.get("contacts") or []
    if not name:
        raise ValueError("Audience name is required.")
    if not isinstance(contacts, list) or len(contacts) > 5000:
        raise ValueError("Audience contacts must be a list of at most 5,000 rows.")
    with tenant_conn(tenant) as conn:
        audience = conn.execute("INSERT INTO campaign_audiences(name,description,created_by) VALUES(%s,%s,%s) RETURNING id",
                                (name, str(data.get("description") or "").strip()[:1000] or None, actor_id)).fetchone()
        aid = audience["id"]
        seen = set()
        for row in contacts:
            if not isinstance(row, dict):
                continue
            full_name = str(row.get("full_name") or "").strip()[:180]
            phone = str(row.get("phone") or "").strip()[:60] or None
            email = str(row.get("email") or "").strip().lower()[:220] or None
            if not full_name or not (phone or email):
                continue
            dedupe = (phone or "", email or "")
            if dedupe in seen:
                continue
            seen.add(dedupe)
            # Consent is recorded only when the importer explicitly supplies both a true flag and its evidence timestamp/source.
            wconsent = _truthy(row.get("whatsapp_consent")) and bool(row.get("whatsapp_consent_at")) and bool(row.get("consent_source"))
            cconsent = _truthy(row.get("calling_consent")) and bool(row.get("calling_consent_at")) and bool(row.get("consent_source"))
            conn.execute("""INSERT INTO campaign_audience_contacts(audience_id,full_name,phone,email,
                whatsapp_consent,whatsapp_consent_at,calling_consent,calling_consent_at,consent_source,suppressed)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (aid, full_name, phone, email, wconsent, row.get("whatsapp_consent_at") if wconsent else None,
                 cconsent, row.get("calling_consent_at") if cconsent else None,
                 str(row.get("consent_source") or "").strip()[:240] or None, _truthy(row.get("suppressed"))))
        conn.execute("""INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'CAMPAIGN_AUDIENCE_CREATED',%s::jsonb)""",
            (actor_id, json.dumps({"audience_id": str(aid), "imported_rows": len(seen)})))
    return next((row for row in list_audiences(tenant) if str(row["id"]) == str(aid)), {"id": aid, "name": name})


def create_audience_from_lead_workbook(tenant: dict[str, Any], actor_id: str, name: str,
                                       content: bytes) -> dict[str, Any]:
    clean_name = str(name or "").strip()[:160]
    if not clean_name:
        raise ValueError("Audience name is required.")
    rows = lead_import_service._parse_workbook(content)
    valid_rows = [row["lead"] for row in rows if row.get("lead") and not row.get("errors")]
    contacts = [{
        "full_name": lead.get("full_name"),
        "phone": lead.get("phone"),
        "email": lead.get("email"),
    } for lead in valid_rows if lead.get("phone") or lead.get("email")]
    if not contacts:
        raise ValueError("The workbook has no valid rows with a phone number or email address.")
    audience = create_audience(tenant, actor_id, {
        "name": clean_name,
        "description": "Imported from the Leads Excel template. Channel consent must be recorded separately.",
        "contacts": contacts,
    })
    imported_rows = int(audience.get("contacts") or 0)
    return {"audience": audience, "total_rows": len(rows), "imported_rows": imported_rows,
            "invalid_rows": len(rows) - imported_rows}


