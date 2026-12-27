from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from backend.tenant.service import tenant_conn


VALID_CHANNELS = {"MANUAL", "WEBSITE", "WHATSAPP", "VOICE", "EMAIL", "API"}
VALID_STATUSES = {"OPEN", "PENDING", "CLOSED"}


def _text(value: Any, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    return value[:max_len] if max_len else value


def list_conversations(
    tenant: dict[str, Any],
    *,
    q: str | None = None,
    status: str | None = None,
    limit: int = 250,
) -> list[dict[str, Any]]:
    clauses = ["1=1"]
    params: list[Any] = []

    if q:
        term = f"%{q.strip()}%"
        clauses.append(
            "(customer_name ILIKE %s OR customer_phone ILIKE %s OR customer_email ILIKE %s)"
        )
        params.extend([term, term, term])

    if status:
        clauses.append("status=%s")
        params.append(status.upper())

    safe_limit = max(1, min(int(limit or 250), 500))
    params.append(safe_limit)

    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            f"""
            SELECT
                c.id,'CRM' AS source,c.customer_name,c.customer_phone,c.customer_email,c.channel,
                c.status,c.assigned_to,c.last_message_at,
                c.created_by,c.created_at,c.updated_at,
                (
                    SELECT m.message_text
                    FROM conversation_messages m
                    WHERE m.conversation_id=c.id
                    ORDER BY m.created_at DESC
                    LIMIT 1
                ) AS last_message
            FROM conversations c
            WHERE {' AND '.join(clauses)}
            ORDER BY COALESCE(c.last_message_at,c.created_at) DESC
            LIMIT %s
            """,
            tuple(params),
        ).fetchall()
    return list(rows)


def list_brain_conversations(
    tenant: dict[str, Any], *, q: str | None = None, status: str | None = None,
    limit: int = 250,
) -> list[dict[str, Any]]:
    clauses = ["s.channel IN ('WEBSITE','VOICE')", "s.direction='INBOUND'"]
    params: list[Any] = []
    status_expression = "CASE WHEN s.outcome_status='HANDOFF_REQUESTED' THEN 'PENDING' WHEN s.outcome_status='ENDED' OR s.status<>'ACTIVE' THEN 'CLOSED' ELSE 'OPEN' END"
    if q:
        term = f"%{q.strip()}%"
        clauses.append("(s.customer_name ILIKE %s OR s.identity_json::text ILIKE %s OR EXISTS (SELECT 1 FROM brain_messages bm WHERE bm.session_id=s.id AND bm.content ILIKE %s))")
        params.extend([term, term, term])
    if status:
        clauses.append(f"({status_expression})=%s")
        params.append(status.upper())
    safe_limit = max(1, min(int(limit or 250), 500))
    params.append(min(safe_limit * 4, 2000))
    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            f"""SELECT s.id,'BRAIN' AS source,s.customer_name,
                       s.identity_json->>'phone' AS customer_phone,
                       s.identity_json->>'email' AS customer_email,
                       CASE WHEN s.channel='VOICE' THEN 'VOICE TEST' ELSE 'WEBSITE BRAIN' END AS channel,
                       {status_expression} AS status,
                       l.assigned_to,s.last_message_at,s.created_at,s.visitor_id,
                       s.linked_lead_id,
                       (SELECT bm.content FROM brain_messages bm WHERE bm.session_id=s.id
                        ORDER BY bm.created_at DESC LIMIT 1) AS last_message
                FROM brain_sessions s
                LEFT JOIN leads l ON l.id=s.linked_lead_id
                WHERE {' AND '.join(clauses)}
                ORDER BY COALESCE(s.last_message_at,s.created_at) DESC LIMIT %s""",
            tuple(params),
        ).fetchall()
    # Join verified sessions by lead, normalized phone, or email. This covers
    # duplicate CRM leads and contact-normalization differences as well as
    # sessions that have no linked lead. Unidentified sessions stay isolated.
    parents: dict[str, str] = {}
    identity_owner: dict[str, str] = {}

    def find(item_id: str) -> str:
        parents.setdefault(item_id, item_id)
        while parents[item_id] != item_id:
            parents[item_id] = parents[parents[item_id]]
            item_id = parents[item_id]
        return item_id

    def union(left: str, right: str) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    row_by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = dict(row)
        session_id = str(item["id"])
        row_by_id[session_id] = item
        find(session_id)
        phone = "".join(ch for ch in str(item.get("customer_phone") or "") if ch.isdigit())
        email = str(item.get("customer_email") or "").strip().lower()
        lead_id = str(item.get("linked_lead_id") or "").strip()
        keys = ([f"LEAD:{lead_id}"] if lead_id else [])
        if len(phone) >= 7:
            keys.append(f"PHONE:{phone}")
        if email:
            keys.append(f"EMAIL:{email}")
        for key in keys:
            owner = identity_owner.setdefault(key, session_id)
            union(session_id, owner)

    grouped: dict[str, dict[str, Any]] = {}
    grouped_rows: dict[str, list[dict[str, Any]]] = {}
    for session_id, item in row_by_id.items():
        grouped_rows.setdefault(find(session_id), []).append(item)
    for items in grouped_rows.values():
        # Input rows are newest first; use the latest session as the visible
        # label/preview, while the thread endpoint receives every member id.
        items.sort(key=lambda item: item.get("last_message_at") or item.get("created_at"), reverse=True)
        item = dict(items[0])
        session_ids = [str(value["id"]) for value in items]
        stable_id = min(session_ids)
        item["id"] = f"THREAD:{stable_id}"
        item["session_ids"] = session_ids
        item["session_count"] = len(items)
        item["created_at"] = min(value["created_at"] for value in items)
        statuses = {str(value.get("status") or "").upper() for value in items}
        item["status"] = (
            "OPEN" if "OPEN" in statuses else
            "PENDING" if "PENDING" in statuses else
            "CLOSED"
        )
        grouped[item["id"]] = item
    return sorted(
        grouped.values(),
        key=lambda item: item.get("last_message_at") or item.get("created_at"),
        reverse=True,
    )[:safe_limit]


def get_conversation(tenant: dict[str, Any], conversation_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        return conn.execute(
            """
            SELECT c.id,c.customer_name,c.customer_phone,c.customer_email,c.channel,c.status,
                   c.assigned_to,c.last_message_at,
                   c.created_by,c.created_at,c.updated_at
            FROM conversations c
            WHERE c.id=%s
            LIMIT 1
            """,
            (conversation_id,),
        ).fetchone()


def list_messages(
    tenant: dict[str, Any],
    conversation_id: str,
    limit: int = 500,
) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            """
            SELECT id,conversation_id,sender_type,sender_name,message_text,created_at
            FROM conversation_messages
            WHERE conversation_id=%s
            ORDER BY created_at ASC
            LIMIT %s
            """,
            (conversation_id, max(1, min(limit, 1000))),
        ).fetchall()
    return list(rows)


def list_brain_messages(
    tenant: dict[str, Any],
    session_id: str,
    *,
    limit: int = 100,
    offset: int = 0,
    session_ids: list[str] | None = None,
) -> dict[str, Any]:
    safe_limit = max(1, min(int(limit or 100), 250))
    safe_offset = max(0, int(offset or 0))
    conversation_key = str(session_id)
    valid_session_ids: list[UUID] = []
    for value in session_ids or []:
        try:
            valid_session_ids.append(UUID(str(value)))
        except (TypeError, ValueError, AttributeError):
            continue
    if valid_session_ids:
        where_sql = "m.session_id=ANY(%s::uuid[]) AND s.channel IN ('WEBSITE','VOICE') AND s.direction='INBOUND'"
        target_values: Any = valid_session_ids
    elif conversation_key.startswith("LEAD:"):
        where_sql = "s.linked_lead_id=%s AND s.channel='WEBSITE' AND s.direction='INBOUND'"
        target_values = conversation_key.removeprefix("LEAD:")
    elif conversation_key.startswith("SESSION:"):
        where_sql = "s.id=%s"
        target_values = conversation_key.removeprefix("SESSION:")
    elif conversation_key.startswith("THREAD:"):
        where_sql = "s.id=%s"
        target_values = conversation_key.removeprefix("THREAD:")
    else:
        # Backward compatibility for links opened before customer grouping.
        where_sql = "s.id=%s"
        target_values = conversation_key
    query = f"""SELECT m.id,m.session_id AS conversation_id,
                      CASE WHEN m.role='CUSTOMER' THEN 'CUSTOMER' ELSE 'ASSISTANT' END AS sender_type,
                      CASE WHEN m.role='CUSTOMER' THEN COALESCE(s.customer_name,'Customer')
                           WHEN s.channel='VOICE' THEN 'AgentOS Voice' ELSE 'Website Brain' END AS sender_name,
                      m.content AS message_text,m.created_at
               FROM brain_messages m JOIN brain_sessions s ON s.id=m.session_id
               WHERE {where_sql}
               ORDER BY m.created_at DESC,m.id DESC LIMIT %s OFFSET %s"""
    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            query,
            (target_values, safe_limit + 1, safe_offset),
        ).fetchall()
    has_more = len(rows) > safe_limit
    page = [dict(row) for row in reversed(rows[:safe_limit])]
    for message in page:
        message["conversation_id"] = conversation_key
    return {
        "items": page,
        "has_more": has_more,
        "next_offset": safe_offset + safe_limit,
    }


def conversation_stats(tenant: dict[str, Any]) -> dict[str, int]:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE status='OPEN') AS open,
                COUNT(*) FILTER (WHERE status='PENDING') AS pending,
                COUNT(*) FILTER (WHERE status='CLOSED') AS closed
            FROM conversations
            """
        ).fetchone()
        brain = conn.execute(
            """WITH customer_threads AS (
                   SELECT COALESCE(linked_lead_id,id) AS thread_id,
                          BOOL_OR(COALESCE(outcome_status,'') NOT IN ('HANDOFF_REQUESTED','ENDED') AND status='ACTIVE') AS is_open,
                          BOOL_OR(outcome_status='HANDOFF_REQUESTED') AS is_pending
                   FROM brain_sessions
                   WHERE channel IN ('WEBSITE','VOICE') AND direction='INBOUND'
                   GROUP BY COALESCE(linked_lead_id,id)
               )
               SELECT COUNT(*) AS total,
                      COUNT(*) FILTER (WHERE is_open) AS open,
                      COUNT(*) FILTER (WHERE NOT is_open AND is_pending) AS pending,
                      COUNT(*) FILTER (WHERE NOT is_open AND NOT is_pending) AS closed
               FROM customer_threads"""
        ).fetchone()
    return {k: int(row[k] or 0) + int(brain[k] or 0) for k in ("total", "open", "pending", "closed")}


def create_conversation(
    tenant: dict[str, Any],
    user_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:

    customer_name = _text(
        data.get("customer_name"),
        180
    )

    if not customer_name:
        raise ValueError(
            "Customer name is required."
        )

    customer_phone = _text(
        data.get("customer_phone"),
        60
    )

    customer_email = _text(
        data.get("customer_email"),
        220
    )

    channel = (
        _text(
            data.get("channel"),
            30
        )
        or "MANUAL"
    ).upper()

    if channel not in VALID_CHANNELS:
        raise ValueError(
            "Invalid conversation channel."
        )

    status = (
        _text(
            data.get("status"),
            30
        )
        or "OPEN"
    ).upper()

    if status not in VALID_STATUSES:
        raise ValueError(
            "Invalid conversation status."
        )

    first_message = _text(
        data.get("first_message")
    )

    with tenant_conn(tenant) as conn:

        # ---------------------------------------------
        # Create conversation
        # ---------------------------------------------

        if first_message:

            row = conn.execute(
                """
                INSERT INTO conversations(
                    customer_name,
                    customer_phone,
                    customer_email,
                    channel,
                    status,
                    created_by,
                    last_message_at,
                    created_at,
                    updated_at
                )
                VALUES(
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    NOW(),
                    NOW(),
                    NOW()
                )
                RETURNING id
                """,
                (
                    customer_name,
                    customer_phone,
                    customer_email,
                    channel,
                    status,
                    user_id
                )
            ).fetchone()

        else:

            row = conn.execute(
                """
                INSERT INTO conversations(
                    customer_name,
                    customer_phone,
                    customer_email,
                    channel,
                    status,
                    created_by,
                    last_message_at,
                    created_at,
                    updated_at
                )
                VALUES(
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    NULL,
                    NOW(),
                    NOW()
                )
                RETURNING id
                """,
                (
                    customer_name,
                    customer_phone,
                    customer_email,
                    channel,
                    status,
                    user_id
                )
            ).fetchone()

        if not row:
            raise RuntimeError(
                "Conversation insert did not return an ID."
            )

        conversation_id = str(
            row["id"]
        )

        # ---------------------------------------------
        # Store first customer message
        # ---------------------------------------------

        if first_message:

            conn.execute(
                """
                INSERT INTO conversation_messages(
                    conversation_id,
                    sender_type,
                    sender_name,
                    message_text,
                    created_at
                )
                VALUES(
                    %s,
                    'CUSTOMER',
                    %s,
                    %s,
                    NOW()
                )
                """,
                (
                    conversation_id,
                    customer_name,
                    first_message
                )
            )

        # ---------------------------------------------
        # Audit
        # ---------------------------------------------

        conn.execute(
            """
            INSERT INTO tenant_audit_logs(
                user_id,
                action,
                details
            )
            VALUES(
                %s,
                'CONVERSATION_CREATED',
                %s::jsonb
            )
            """,
            (
                user_id,
                json.dumps({
                    "conversation_id":
                        conversation_id,

                    "customer_name":
                        customer_name,

                    "channel":
                        channel
                })
            )
        )

    return get_conversation(
        tenant,
        conversation_id
    )


def add_message(
    tenant: dict[str, Any],
    user_id: str,
    user_name: str,
    conversation_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    if not get_conversation(tenant, conversation_id):
        raise ValueError("Conversation not found.")

    message_text = _text(data.get("message_text"))
    if not message_text:
        raise ValueError("Message is required.")

    sender_type = (_text(data.get("sender_type"), 20) or "AGENT").upper()
    if sender_type not in {"CUSTOMER", "AGENT"}:
        sender_type = "AGENT"

    sender_name = (
        _text(data.get("sender_name"), 180)
        or (user_name if sender_type == "AGENT" else None)
    )

    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            INSERT INTO conversation_messages(
                conversation_id,sender_type,sender_name,message_text
            )
            VALUES(%s,%s,%s,%s)
            RETURNING id,conversation_id,sender_type,sender_name,message_text,created_at
            """,
            (conversation_id, sender_type, sender_name, message_text),
        ).fetchone()

        conn.execute(
            """
            UPDATE conversations
            SET last_message_at=NOW(),updated_at=NOW()
            WHERE id=%s
            """,
            (conversation_id,),
        )

    return row


def update_conversation_status(
    tenant: dict[str, Any],
    user_id: str,
    conversation_id: str,
    status: str,
) -> dict[str, Any]:
    clean = (_text(status, 30) or "").upper()
    if clean not in VALID_STATUSES:
        raise ValueError("Invalid conversation status.")
    if not get_conversation(tenant, conversation_id):
        raise ValueError("Conversation not found.")

    with tenant_conn(tenant) as conn:
        conn.execute(
            "UPDATE conversations SET status=%s,updated_at=NOW() WHERE id=%s",
            (clean, conversation_id),
        )
        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'CONVERSATION_STATUS_CHANGED',%s::jsonb)
            """,
            (
                user_id,
                json.dumps({
                    "conversation_id": str(conversation_id),
                    "status": clean,
                }),
            ),
        )

    return get_conversation(tenant, conversation_id)
