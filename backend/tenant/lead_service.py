from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from backend.tenant.service import tenant_conn

STAGES = {
    "NEW", "CONTACTED", "QUALIFIED", "PROPERTY_SHARED",
    "VIEWING", "WON", "LOST"
}
PURPOSES = {"SALE", "RENT"}


def _text(value: Any, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    return value[:max_len] if max_len else value


def _decimal(value: Any, field: str) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a valid number.")
    if parsed < 0:
        raise ValueError(f"{field} cannot be negative.")
    return parsed


def _int(value: Any, field: str) -> int | None:
    if value in (None, ""):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a whole number.")
    if parsed < 0:
        raise ValueError(f"{field} cannot be negative.")
    return parsed


def normalize_lead(data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}

    if not partial or "full_name" in data:
        name = _text(data.get("full_name"), 180)
        if not name:
            raise ValueError("Lead name is required.")
        out["full_name"] = name

    for field, max_len in {
        "phone": 60,
        "email": 220,
        "lead_source": 100,
        "preferred_area": 160,
        "property_type": 80,
        "currency": 12,
        "notes": None,
    }.items():
        if partial and field not in data:
            continue
        value = _text(data.get(field), max_len)
        if field == "email" and value:
            value = value.lower()
        if field == "currency":
            value = (value or "AED").upper()
        out[field] = value

    if not partial or "stage_code" in data:
        stage = (_text(data.get("stage_code"), 40) or "NEW").upper()
        if stage not in STAGES:
            raise ValueError("Invalid pipeline stage.")
        out["stage_code"] = stage

    if not partial or "assigned_to" in data:
        assigned_to = _text(data.get("assigned_to"), 36)
        if assigned_to:
            try:
                assigned_to = str(UUID(assigned_to))
            except (TypeError, ValueError, AttributeError):
                raise ValueError("Assigned agent is invalid.")
        out["assigned_to"] = assigned_to

    if not partial or "purpose" in data:
        purpose = _text(data.get("purpose"), 20)
        if purpose:
            purpose = purpose.upper()
            if purpose not in PURPOSES:
                raise ValueError("Purpose must be SALE or RENT.")
        out["purpose"] = purpose

    if not partial or "bedrooms" in data:
        out["bedrooms"] = _int(data.get("bedrooms"), "Bedrooms")
    if not partial or "budget_min" in data:
        out["budget_min"] = _decimal(data.get("budget_min"), "Minimum budget")
    if not partial or "budget_max" in data:
        out["budget_max"] = _decimal(data.get("budget_max"), "Maximum budget")

    if out.get("budget_min") is not None and out.get("budget_max") is not None:
        if out["budget_min"] > out["budget_max"]:
            raise ValueError("Minimum budget cannot exceed maximum budget.")

    return out


def list_stages(tenant: dict[str, Any]) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        # Retire the removed intermediate stages in existing workspaces.
        # Preserve their leads in the nearest remaining active pipeline stage.
        moved = conn.execute(
            """WITH retired AS (
                   SELECT id,stage_code FROM leads
                   WHERE stage_code IN ('INTERESTED','NEGOTIATION')
                   FOR UPDATE
               )
               UPDATE leads l SET stage_code='VIEWING',updated_at=NOW()
               FROM retired r WHERE l.id=r.id
               RETURNING l.id,r.stage_code AS from_stage"""
        ).fetchall()
        for lead in moved:
            conn.execute(
                """INSERT INTO tenant_audit_logs(user_id,action,details)
                   VALUES(NULL,'PIPELINE_STAGE_MERGED',%s::jsonb)""",
                (json.dumps({
                    "lead_id": str(lead["id"]),
                    "from_stage": lead["from_stage"],
                    "to_stage": "VIEWING",
                }),),
            )
        conn.execute("UPDATE pipeline_stages SET name='Viewing' WHERE code='VIEWING'")
        conn.execute("DELETE FROM pipeline_stages WHERE code IN ('INTERESTED','NEGOTIATION')")
        return list(conn.execute(
            "SELECT code,name,display_order,is_closed,is_won FROM pipeline_stages ORDER BY display_order"
        ).fetchall())


def list_agents(tenant: dict[str, Any]) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        return list(conn.execute(
            """SELECT u.id,u.full_name
               FROM tenant_users u
               LEFT JOIN roles r ON r.id=u.role_id
               WHERE u.status='ACTIVE' AND COALESCE(r.code,u.role)='AGENT'
               ORDER BY u.full_name"""
        ).fetchall())


def _validate_agent_assignment(
    conn,
    assigned_to: str | None,
    *,
    allow_existing_inactive: bool = False,
) -> None:
    if not assigned_to:
        return
    active_clause = "" if allow_existing_inactive else "AND u.status='ACTIVE'"
    agent = conn.execute(
        f"""SELECT 1
           FROM tenant_users u
           LEFT JOIN roles r ON r.id=u.role_id
           WHERE u.id=%s {active_clause}
             AND COALESCE(r.code,u.role)='AGENT'
           LIMIT 1""",
        (assigned_to,),
    ).fetchone()
    if not agent:
        raise ValueError("Choose an active agent from this workspace.")


def list_leads(tenant: dict[str, Any], *, q: str | None = None, stage: str | None = None, limit: int = 300) -> list[dict[str, Any]]:
    clauses = ["l.status='ACTIVE'"]
    params: list[Any] = []
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(l.full_name ILIKE %s OR l.phone ILIKE %s OR l.email ILIKE %s OR l.preferred_area ILIKE %s)")
        params.extend([like] * 4)
    if stage:
        clauses.append("l.stage_code=%s")
        params.append(stage.upper())
    params.append(max(1, min(int(limit or 300), 500)))
    with tenant_conn(tenant) as conn:
        return list(conn.execute(f"""
            SELECT l.id,l.full_name,l.phone,l.email,l.lead_source,l.stage_code,
                   s.name AS stage_name,l.assigned_to,u.full_name AS assigned_to_name,
                   l.purpose,l.preferred_area,l.property_type,
                   l.bedrooms,l.budget_min,l.budget_max,l.currency,l.notes,l.status,
                   l.created_at,l.updated_at
            FROM leads l
            JOIN pipeline_stages s ON s.code=l.stage_code
            LEFT JOIN tenant_users u ON u.id=l.assigned_to
            WHERE {' AND '.join(clauses)}
            ORDER BY l.updated_at DESC,l.created_at DESC
            LIMIT %s
        """, tuple(params)).fetchall())


def get_lead(tenant: dict[str, Any], lead_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        return conn.execute("""
            SELECT l.*,s.name AS stage_name,u.full_name AS assigned_to_name
            FROM leads l JOIN pipeline_stages s ON s.code=l.stage_code
            LEFT JOIN tenant_users u ON u.id=l.assigned_to
            WHERE l.id=%s LIMIT 1
        """, (lead_id,)).fetchone()


def _audit(conn, user_id: str, action: str, details: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO tenant_audit_logs(user_id,action,details) VALUES(%s,%s,%s::jsonb)",
        (user_id, action, json.dumps(details)),
    )


def _ensure_unique_phone(conn, phone: str | None, *, exclude_lead_id: str | None = None) -> None:
    digits = re.sub(r"\D", "", str(phone or ""))
    if not digits:
        return

    # Serialize concurrent writes for the same normalized number, then check
    # all active CRM leads regardless of spaces, punctuation, or country prefix formatting.
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (digits,))
    query = """SELECT id FROM leads
               WHERE status='ACTIVE'
                 AND regexp_replace(COALESCE(phone,''),'[^0-9]','','g')=%s"""
    params: list[Any] = [digits]
    if exclude_lead_id:
        query += " AND id<>%s"
        params.append(exclude_lead_id)
    query += " LIMIT 1"
    if conn.execute(query, tuple(params)).fetchone():
        raise ValueError("This phone number is already used by another active lead.")


def phone_in_use(tenant: dict[str, Any], phone: str | None, *, exclude_lead_id: str | None = None) -> bool:
    digits = re.sub(r"\D", "", str(phone or ""))
    if not digits:
        return False
    query = """SELECT 1 FROM leads
               WHERE status='ACTIVE'
                 AND regexp_replace(COALESCE(phone,''),'[^0-9]','','g')=%s"""
    params: list[Any] = [digits]
    if exclude_lead_id:
        query += " AND id<>%s"
        params.append(exclude_lead_id)
    query += " LIMIT 1"
    with tenant_conn(tenant) as conn:
        return bool(conn.execute(query, tuple(params)).fetchone())


def create_lead(tenant: dict[str, Any], user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    values = normalize_lead(data)
    columns = list(values.keys()) + ["created_by"]
    params = list(values.values()) + [user_id]
    placeholders = ",".join(["%s"] * len(columns))
    with tenant_conn(tenant) as conn:
        _ensure_unique_phone(conn, values.get("phone"))
        _validate_agent_assignment(conn, values.get("assigned_to"))
        row = conn.execute(
            f"INSERT INTO leads ({','.join(columns)}) VALUES ({placeholders}) RETURNING id",
            tuple(params),
        ).fetchone()
        if not row:
            raise RuntimeError("Lead insert did not return an ID.")
        lead_id = str(row["id"])
        _audit(conn, user_id, "LEAD_CREATED", {"lead_id": lead_id, "name": values["full_name"]})
    return get_lead(tenant, lead_id)


def update_lead(tenant: dict[str, Any], user_id: str, lead_id: str, data: dict[str, Any]) -> dict[str, Any]:
    existing = get_lead(tenant, lead_id)
    if not existing:
        raise ValueError("Lead not found.")
    values = normalize_lead(data, partial=True)
    if not values:
        return get_lead(tenant, lead_id)
    assignments = [f"{column}=%s" for column in values]
    with tenant_conn(tenant) as conn:
        if "phone" in values:
            _ensure_unique_phone(conn, values.get("phone"), exclude_lead_id=str(lead_id))
        assigned_to = values.get("assigned_to")
        _validate_agent_assignment(
            conn,
            assigned_to,
            allow_existing_inactive=(
                assigned_to is not None
                and str(existing.get("assigned_to") or "") == str(assigned_to)
            ),
        )
        conn.execute(
            f"UPDATE leads SET {', '.join(assignments)},updated_at=NOW() WHERE id=%s",
            tuple(list(values.values()) + [lead_id]),
        )
        _audit(conn, user_id, "LEAD_UPDATED", {"lead_id": str(lead_id)})
    return get_lead(tenant, lead_id)


def move_stage(tenant: dict[str, Any], user_id: str, lead_id: str, stage_code: str) -> dict[str, Any]:
    stage = (stage_code or "").strip().upper()
    if stage not in STAGES:
        raise ValueError("Invalid pipeline stage.")

    existing = get_lead(tenant, lead_id)
    if not existing:
        raise ValueError("Lead not found.")

    old_stage = existing["stage_code"]
    with tenant_conn(tenant) as conn:
        conn.execute(
            "UPDATE leads SET stage_code=%s,updated_at=NOW() WHERE id=%s",
            (stage, lead_id),
        )
        _audit(conn, user_id, "LEAD_STAGE_CHANGED", {
            "lead_id": str(lead_id),
            "from_stage": old_stage,
            "to_stage": stage,
        })
    return get_lead(tenant, lead_id)


def archive_lead(tenant: dict[str, Any], user_id: str, lead_id: str) -> None:
    if not get_lead(tenant, lead_id):
        raise ValueError("Lead not found.")
    with tenant_conn(tenant) as conn:
        conn.execute("UPDATE leads SET status='ARCHIVED',updated_at=NOW() WHERE id=%s", (lead_id,))
        _audit(conn, user_id, "LEAD_ARCHIVED", {"lead_id": str(lead_id)})


def pipeline_data(tenant: dict[str, Any]) -> list[dict[str, Any]]:
    stages = list_stages(tenant)
    leads = list_leads(tenant, limit=500)
    return [
        {**stage, "leads": [lead for lead in leads if lead["stage_code"] == stage["code"]]}
        for stage in stages
    ]


def lead_stats(tenant: dict[str, Any]) -> dict[str, int]:
    with tenant_conn(tenant) as conn:
        row = conn.execute("""
            SELECT
                COUNT(*) FILTER (WHERE status='ACTIVE') AS total,
                COUNT(*) FILTER (WHERE status='ACTIVE' AND stage_code='NEW') AS new,
                COUNT(*) FILTER (WHERE status='ACTIVE' AND stage_code='QUALIFIED') AS qualified,
                COUNT(*) FILTER (WHERE status='ACTIVE' AND stage_code='WON') AS won
            FROM leads
        """).fetchone()
    return {k: int(row[k] or 0) for k in ("total", "new", "qualified", "won")}
