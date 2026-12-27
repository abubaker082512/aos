from __future__ import annotations

from datetime import datetime
import json
from typing import Any
from uuid import UUID

from backend.tenant.service import tenant_conn

STATUSES = {"PROPOSED", "CONFIRMED", "COMPLETED", "CANCELLED", "NO_SHOW"}
_VIEWING_ASSIGNMENT_SCHEMA_READY: set[str] = set()


def ensure_viewing_assignment_schema(tenant: dict[str, Any]) -> None:
    database = str(tenant.get("database_name") or tenant.get("slug") or "")
    if database in _VIEWING_ASSIGNMENT_SCHEMA_READY:
        return
    with tenant_conn(tenant) as conn:
        conn.execute("""
            ALTER TABLE viewings
            ADD COLUMN IF NOT EXISTS assigned_user_id UUID
            REFERENCES tenant_users(id) ON DELETE SET NULL
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS ix_viewings_assigned_user ON viewings(assigned_user_id)")
        conn.execute("""
            UPDATE viewings v
            SET assigned_user_id = u.id
            FROM (
                SELECT full_name, MIN(id::text)::uuid AS id
                FROM tenant_users
                WHERE status='ACTIVE'
                GROUP BY full_name
                HAVING COUNT(*)=1
            ) u
            WHERE v.assigned_user_id IS NULL
              AND v.assigned_agent_name = u.full_name
        """)
    _VIEWING_ASSIGNMENT_SCHEMA_READY.add(database)


def _text(value: Any, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    return value[:max_len] if max_len else value


def _datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if not value:
        raise ValueError("Viewing date and time are required.")
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Viewing date and time are invalid.") from exc


def normalize_viewing(data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for field in ("lead_id", "property_id"):
        if partial and field not in data:
            continue
        value = _text(data.get(field), 64)
        if not value:
            raise ValueError(f"{field.replace('_', ' ').title()} is required.")
        out[field] = value

    if not partial or "scheduled_at" in data:
        out["scheduled_at"] = _datetime(data.get("scheduled_at"))

    if not partial or "status" in data:
        status = (_text(data.get("status"), 30) or "PROPOSED").upper()
        if status not in STATUSES:
            raise ValueError("Invalid viewing status.")
        out["status"] = status

    for field, max_len in {
        "assigned_agent_name": 160,
        "assigned_agent_phone": 60,
        "notes": None,
    }.items():
        if partial and field not in data:
            continue
        out[field] = _text(data.get(field), max_len)
    if not partial or "assigned_user_id" in data:
        out["assigned_user_id"] = _text(data.get("assigned_user_id"), 64)
    return out


def _active_assignee(conn, assigned_user_id: str | None) -> dict[str, Any] | None:
    if not assigned_user_id:
        return None
    user = conn.execute(
        "SELECT id,full_name FROM tenant_users WHERE id=%s AND status='ACTIVE' LIMIT 1",
        (assigned_user_id,),
    ).fetchone()
    if not user:
        raise ValueError("Choose an active workspace user or leave the viewing unassigned.")
    return user


def list_viewings(tenant: dict[str, Any], *, status: str | None = None, upcoming_only: bool = False, limit: int = 200) -> list[dict[str, Any]]:
    ensure_viewing_assignment_schema(tenant)
    clauses = ["1=1"]
    params: list[Any] = []
    if status:
        clauses.append("v.status=%s")
        params.append(status.upper())
    if upcoming_only:
        clauses.append("v.scheduled_at >= NOW()")
    params.append(max(1, min(int(limit or 200), 500)))
    with tenant_conn(tenant) as conn:
        return list(conn.execute(f"""
            SELECT v.id,v.lead_id,l.full_name AS lead_name,l.phone AS lead_phone,
                   v.property_id,p.reference_number,p.title AS property_title,
                   v.scheduled_at,v.status,v.assigned_user_id,
                   COALESCE(u.full_name,v.assigned_agent_name) AS assigned_agent_name,
                   v.assigned_agent_phone,v.notes,v.created_at,v.updated_at,'MANUAL' AS source
            FROM viewings v
            JOIN leads l ON l.id=v.lead_id
            JOIN properties p ON p.id=v.property_id
            LEFT JOIN tenant_users u ON u.id=v.assigned_user_id
            WHERE {' AND '.join(clauses)}
            ORDER BY v.scheduled_at ASC
            LIMIT %s
        """, tuple(params)).fetchall())


def get_viewing(tenant: dict[str, Any], viewing_id: str) -> dict[str, Any] | None:
    ensure_viewing_assignment_schema(tenant)
    with tenant_conn(tenant) as conn:
        return conn.execute("""
            SELECT v.id,v.lead_id,l.full_name AS lead_name,v.property_id,
                   p.reference_number,p.title AS property_title,v.scheduled_at,v.status,
                   v.assigned_user_id,COALESCE(u.full_name,v.assigned_agent_name) AS assigned_agent_name,
                   v.assigned_agent_phone,v.notes,v.created_at,v.updated_at
            FROM viewings v JOIN leads l ON l.id=v.lead_id JOIN properties p ON p.id=v.property_id
            LEFT JOIN tenant_users u ON u.id=v.assigned_user_id
            WHERE v.id=%s LIMIT 1
        """, (viewing_id,)).fetchone()


def create_viewing(tenant: dict[str, Any], user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    ensure_viewing_assignment_schema(tenant)
    values = normalize_viewing(data)
    available_properties = list_customer_shown_properties(tenant, values["lead_id"])
    if not any(str(item["id"]) == str(values["property_id"]) for item in available_properties):
        raise ValueError("Choose a property associated with this lead.")
    with tenant_conn(tenant) as conn:
        if not conn.execute("SELECT 1 FROM leads WHERE id=%s AND status='ACTIVE'", (values["lead_id"],)).fetchone():
            raise ValueError("Lead not found.")
        if not conn.execute("SELECT 1 FROM properties WHERE id=%s AND status='ACTIVE'", (values["property_id"],)).fetchone():
            raise ValueError("Property not found.")
        assignee = _active_assignee(conn, values.get("assigned_user_id"))
        values["assigned_agent_name"] = assignee["full_name"] if assignee else None
        values["assigned_agent_phone"] = None
        columns = list(values.keys()) + ["created_by"]
        row = conn.execute(
            f"INSERT INTO viewings ({','.join(columns)}) VALUES ({','.join(['%s']*len(columns))}) RETURNING id",
            tuple(list(values.values()) + [user_id]),
        ).fetchone()
        viewing_id = str(row["id"])
        conn.execute("UPDATE leads SET stage_code='VIEWING',updated_at=NOW() WHERE id=%s", (values["lead_id"],))
        conn.execute(
            "INSERT INTO tenant_audit_logs(user_id,action,details) VALUES(%s,'VIEWING_CREATED',%s::jsonb)",
            (user_id, json.dumps({
                "viewing_id": viewing_id,
                "lead_id": values["lead_id"],
                "property_id": values["property_id"],
                "changes": {
                    "Scheduled time": {"from": None, "to": values["scheduled_at"].isoformat()},
                    "Status": {"from": None, "to": values["status"]},
                    "Assigned user": {"from": None, "to": values["assigned_agent_name"] or "Unassigned"},
                },
            }, default=str)),
        )
    return get_viewing(tenant, viewing_id)


def update_viewing(tenant: dict[str, Any], user_id: str, viewing_id: str, data: dict[str, Any]) -> dict[str, Any]:
    ensure_viewing_assignment_schema(tenant)
    existing = get_viewing(tenant, viewing_id)
    if not existing:
        raise ValueError("Viewing not found.")
    values = normalize_viewing(data, partial=True)
    if not values:
        return get_viewing(tenant, viewing_id)
    lead_id = values.get("lead_id", existing["lead_id"])
    property_id = values.get("property_id", existing["property_id"])
    if "lead_id" in values or "property_id" in values:
        preserve_existing_property = (
            str(lead_id) == str(existing["lead_id"])
            and str(property_id) == str(existing["property_id"])
        )
        available_properties = list_customer_shown_properties(
            tenant, lead_id,
            existing["property_id"] if preserve_existing_property else None,
        )
        if not any(str(item["id"]) == str(property_id) for item in available_properties):
            raise ValueError("Choose a property associated with this lead.")
    if "property_id" in values:
        with tenant_conn(tenant) as conn:
            property_row = conn.execute(
                "SELECT id FROM properties WHERE id=%s AND (status='ACTIVE' OR id=%s)",
                (property_id, existing["property_id"]),
            ).fetchone()
            if not property_row:
                raise ValueError("Choose an active property.")
    if "lead_id" in values:
        with tenant_conn(tenant) as conn:
            lead_row = conn.execute(
                "SELECT id FROM leads WHERE id=%s AND status='ACTIVE'",
                (lead_id,),
            ).fetchone()
            if not lead_row:
                raise ValueError("Choose an active lead.")
    if "assigned_user_id" in values:
        with tenant_conn(tenant) as conn:
            assignee = _active_assignee(conn, values["assigned_user_id"])
        values["assigned_agent_name"] = assignee["full_name"] if assignee else None
        values["assigned_agent_phone"] = None
    with tenant_conn(tenant) as conn:
        changes: dict[str, dict[str, Any]] = {}
        if "lead_id" in values and str(values["lead_id"]) != str(existing["lead_id"]):
            new_lead = conn.execute("SELECT full_name FROM leads WHERE id=%s", (values["lead_id"],)).fetchone()
            changes["Lead"] = {"from": existing.get("lead_name"), "to": new_lead["full_name"] if new_lead else str(values["lead_id"])}
        if "property_id" in values and str(values["property_id"]) != str(existing["property_id"]):
            new_property = conn.execute("SELECT reference_number,title FROM properties WHERE id=%s", (values["property_id"],)).fetchone()
            old_property = f"{existing.get('reference_number') or ''} · {existing.get('property_title') or ''}".strip(" ·")
            new_property_label = f"{new_property['reference_number']} · {new_property['title']}" if new_property else str(values["property_id"])
            changes["Property"] = {"from": old_property, "to": new_property_label}
        if "scheduled_at" in values and values["scheduled_at"] != existing["scheduled_at"]:
            changes["Scheduled time"] = {"from": str(existing["scheduled_at"]), "to": values["scheduled_at"].isoformat()}
        if "status" in values and values["status"] != existing["status"]:
            changes["Status"] = {"from": existing["status"], "to": values["status"]}
        if "notes" in values and (values["notes"] or "") != (existing.get("notes") or ""):
            changes["Notes"] = {"from": existing.get("notes") or "—", "to": values["notes"] or "—"}
        if "assigned_user_id" in values:
            old_assignee_id = str(existing.get("assigned_user_id") or "")
            new_assignee_id = str(values.get("assigned_user_id") or "")
            if old_assignee_id != new_assignee_id:
                new_name = values.get("assigned_agent_name") or "Unassigned"
                changes["Assigned user"] = {"from": existing.get("assigned_agent_name") or "Unassigned", "to": new_name}
        assignments = [f"{column}=%s" for column in values]
        conn.execute(
            f"UPDATE viewings SET {', '.join(assignments)},updated_at=NOW() WHERE id=%s",
            tuple(list(values.values()) + [viewing_id]),
        )
        conn.execute(
            "INSERT INTO tenant_audit_logs(user_id,action,details) VALUES(%s,'VIEWING_UPDATED',%s::jsonb)",
            (user_id, json.dumps({"viewing_id": viewing_id, "changes": changes}, default=str)),
        )
    return get_viewing(tenant, viewing_id)


def viewing_stats(tenant: dict[str, Any]) -> dict[str, int]:
    with tenant_conn(tenant) as conn:
        row = conn.execute("""
            SELECT
                COUNT(*) FILTER (WHERE scheduled_at >= NOW() AND status IN ('PROPOSED','CONFIRMED')) AS upcoming,
                COUNT(*) FILTER (WHERE status='CONFIRMED') AS confirmed,
                COUNT(*) FILTER (WHERE status='COMPLETED') AS completed,
                COUNT(*) FILTER (WHERE status='CANCELLED') AS cancelled
            FROM viewings
        """).fetchone()
    return {k: int(row[k] or 0) for k in ("upcoming", "confirmed", "completed", "cancelled")}


def list_active_properties(tenant: dict[str, Any], include_property_id: str | None = None) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        return list(conn.execute("""
            SELECT id,reference_number,title,purpose,property_type,area,price,currency
            FROM properties
            WHERE status='ACTIVE' OR id=%s
            ORDER BY title
        """, (include_property_id or "00000000-0000-0000-0000-000000000000",)).fetchall())


def list_brain_requests(tenant: dict[str, Any], limit: int = 200) -> list[dict[str, Any]]:
    """Pending chatbot enquiries are separate from confirmed/scheduled viewings."""
    with tenant_conn(tenant) as conn:
        return list(conn.execute("""
            SELECT r.id, r.lead_id, l.full_name AS lead_name, l.phone AS lead_phone,
                   l.whatsapp_phone, r.property_id, p.reference_number,
                   p.title AS property_title, r.request_type,
                   r.preferred_time_text, r.status, r.created_at,
                   r.assigned_agent_id AS assigned_to,
                   CASE WHEN r.assigned_agent_id IS NOT NULL THEN u.full_name ELSE NULL END AS assigned_agent_name,
                   CASE WHEN r.assigned_agent_id IS NOT NULL THEN 'ASSIGNED' ELSE 'PENDING' END AS assignment_status,
                   'BRAIN' AS source
            FROM brain_agent_requests r
            JOIN leads l ON l.id=r.lead_id
            LEFT JOIN properties p ON p.id=r.property_id
            LEFT JOIN tenant_users u ON u.id=r.assigned_agent_id
            WHERE r.request_type='VIEWING'
            ORDER BY r.created_at DESC LIMIT %s
        """, (max(1,min(int(limit),500)),)).fetchall())


def assign_brain_request(tenant: dict[str, Any], user_id: str, request_id: str,
                         assigned_to: str | None) -> dict[str, Any]:
    assigned_to = str(assigned_to).strip() if assigned_to else None
    with tenant_conn(tenant) as conn:
        request_row = conn.execute(
            """SELECT r.id,r.lead_id,r.assigned_agent_id,u.full_name AS assigned_agent_name
               FROM brain_agent_requests r
               LEFT JOIN tenant_users u ON u.id=r.assigned_agent_id
               WHERE r.id=%s LIMIT 1 FOR UPDATE OF r""",
            (request_id,),
        ).fetchone()
        if not request_row:
            raise ValueError("Viewing request not found.")
        assigned_name = None
        if assigned_to:
            user = conn.execute(
                "SELECT full_name FROM tenant_users WHERE id=%s AND status='ACTIVE' LIMIT 1",
                (assigned_to,),
            ).fetchone()
            if not user:
                raise ValueError("Choose an active workspace user or leave the request unassigned.")
            assigned_name = user["full_name"]
        conn.execute("UPDATE leads SET assigned_to=%s,updated_at=NOW() WHERE id=%s",
                     (assigned_to, request_row["lead_id"]))
        conn.execute("UPDATE brain_agent_requests SET assigned_agent_id=%s,updated_at=NOW() WHERE id=%s",
                     (assigned_to, request_id))
        old_assigned_id = str(request_row.get("assigned_agent_id") or "")
        new_assigned_id = str(assigned_to or "")
        if old_assigned_id != new_assigned_id:
            conn.execute(
                """INSERT INTO tenant_audit_logs(user_id,action,details)
                   VALUES(%s,'BRAIN_VIEWING_REQUEST_ASSIGNED',%s::jsonb)""",
                (user_id, json.dumps({
                    "request_id": str(request_id),
                    "lead_id": str(request_row["lead_id"]),
                    "assigned_to": assigned_to,
                    "changes": {
                        "Assigned user": {
                            "from": request_row.get("assigned_agent_name") or "Unassigned",
                            "to": assigned_name or "Unassigned",
                        },
                    },
                })),
            )
    return next((item for item in list_brain_requests(tenant) if str(item["id"]) == str(request_id)), {})


def list_viewing_activity(tenant: dict[str, Any], record_id: str, source: str,
                          limit: int = 100) -> list[dict[str, Any]]:
    source = str(source or "").upper()
    if source == "BRAIN":
        action = "BRAIN_VIEWING_REQUEST_ASSIGNED"
        id_key = "request_id"
    elif source == "MANUAL":
        action = None
        id_key = "viewing_id"
    else:
        raise ValueError("Invalid viewing activity source.")
    with tenant_conn(tenant) as conn:
        if action:
            query = """SELECT a.id,a.action,a.details,a.created_at,
                              COALESCE(u.full_name,'Workspace user') AS actor_name
                       FROM tenant_audit_logs a
                       LEFT JOIN tenant_users u ON u.id=a.user_id
                       WHERE a.action=%s AND a.details->>%s=%s
                       ORDER BY a.created_at DESC,a.id DESC LIMIT %s"""
            params = (action, id_key, str(record_id), max(1, min(int(limit or 100), 200)))
        else:
            query = """SELECT a.id,a.action,a.details,a.created_at,
                              COALESCE(u.full_name,'Workspace user') AS actor_name
                       FROM tenant_audit_logs a
                       LEFT JOIN tenant_users u ON u.id=a.user_id
                       WHERE a.action IN ('VIEWING_CREATED','VIEWING_UPDATED')
                         AND a.details->>%s=%s
                       ORDER BY a.created_at DESC,a.id DESC LIMIT %s"""
            params = (id_key, str(record_id), max(1, min(int(limit or 100), 200)))
        return list(conn.execute(query, params).fetchall())


def list_customer_shown_properties(tenant: dict[str, Any], lead_id: str,
                                  include_property_id: str | None = None) -> list[dict[str, Any]]:
    """Return active listings shown to this lead or matching saved lead requirements."""
    try:
        clean_lead_id = str(UUID(str(lead_id)))
    except (TypeError, ValueError, AttributeError):
        return []
    with tenant_conn(tenant) as conn:
        sessions = conn.execute(
            """SELECT state_json FROM brain_sessions
               WHERE linked_lead_id=%s AND channel='WEBSITE' AND direction='INBOUND'
               ORDER BY updated_at DESC LIMIT 50""",
            (clean_lead_id,),
        ).fetchall()
        request_rows = conn.execute(
            """SELECT property_id FROM brain_agent_requests
               WHERE lead_id=%s AND property_id IS NOT NULL
               ORDER BY created_at DESC LIMIT 100""",
            (clean_lead_id,),
        ).fetchall()
        property_ids: list[str] = []
        for session in sessions:
            state = session.get("state_json") or {}
            system = (state.get("_system") or state.get("system")) if isinstance(state, dict) else {}
            ids = system.get("last_shown_property_ids") if isinstance(system, dict) else None
            if not isinstance(ids, list) and isinstance(state, dict):
                ids = state.get("last_shown_property_ids")
            for raw_id in ids if isinstance(ids, list) else []:
                try:
                    property_id = str(UUID(str(raw_id)))
                except (TypeError, ValueError, AttributeError):
                    continue
                if property_id not in property_ids:
                    property_ids.append(property_id)
        for request_row in request_rows:
            try:
                property_id = str(UUID(str(request_row["property_id"])))
            except (TypeError, ValueError, AttributeError):
                continue
            if property_id not in property_ids:
                property_ids.append(property_id)
        has_recorded_properties = bool(property_ids)
        if include_property_id:
            try:
                existing_id = str(UUID(str(include_property_id)))
            except (TypeError, ValueError, AttributeError):
                existing_id = ""
            if existing_id and existing_id not in property_ids:
                property_ids.append(existing_id)
        related = []
        if property_ids:
            related = list(conn.execute(
                """SELECT id,reference_number,title,purpose,property_type,area,price,currency
                   FROM properties WHERE id=ANY(%s::uuid[]) AND status='ACTIVE'
                   ORDER BY array_position(%s::uuid[],id)""",
                (property_ids, property_ids),
            ).fetchall())
        if related and has_recorded_properties:
            return related

        # Older/manual leads may have qualification details without a linked
        # Brain session or viewing request. Offer only listings matching those
        # saved requirements; never fall back to every active property.
        lead = conn.execute(
            """SELECT purpose,preferred_area,property_type,bedrooms,budget_min,budget_max,currency
               FROM leads WHERE id=%s AND status='ACTIVE' LIMIT 1""",
            (clean_lead_id,),
        ).fetchone()
        if not lead:
            return []

        clauses = ["status='ACTIVE'"]
        params: list[Any] = []
        if lead.get("purpose") in {"SALE", "RENT"}:
            clauses.append("purpose=%s")
            params.append(lead["purpose"])
        if lead.get("preferred_area"):
            clauses.append("(area ILIKE %s OR community ILIKE %s OR building ILIKE %s)")
            area = f"%{lead['preferred_area'].strip()}%"
            params.extend([area, area, area])
        if lead.get("property_type"):
            clauses.append("property_type ILIKE %s")
            params.append(f"%{lead['property_type'].strip()}%")
        if lead.get("bedrooms") is not None:
            clauses.append("bedrooms=%s")
            params.append(lead["bedrooms"])
        if lead.get("budget_min") is not None:
            clauses.append("price >= %s")
            params.append(lead["budget_min"])
        if lead.get("budget_max") is not None:
            clauses.append("price <= %s")
            params.append(lead["budget_max"])
        if (lead.get("budget_min") is not None or lead.get("budget_max") is not None) and lead.get("currency"):
            clauses.append("currency=%s")
            params.append(lead["currency"])
        if len(clauses) == 1:
            if not include_property_id:
                return []
            current = conn.execute(
                """SELECT id,reference_number,title,purpose,property_type,area,price,currency
                   FROM properties WHERE id=%s AND status='ACTIVE' LIMIT 1""",
                (include_property_id,),
            ).fetchone()
            return [current] if current else []
        params.append(100)
        matches = list(conn.execute(
            f"""SELECT id,reference_number,title,purpose,property_type,area,price,currency
                FROM properties WHERE {' AND '.join(clauses)}
                ORDER BY updated_at DESC,created_at DESC LIMIT %s""",
            tuple(params),
        ).fetchall())
        if include_property_id and not any(str(item["id"]) == str(include_property_id) for item in matches):
            existing = conn.execute(
                """SELECT id,reference_number,title,purpose,property_type,area,price,currency
                   FROM properties WHERE id=%s AND status='ACTIVE' LIMIT 1""",
                (include_property_id,),
            ).fetchone()
            if existing:
                matches.insert(0, existing)
        return matches
