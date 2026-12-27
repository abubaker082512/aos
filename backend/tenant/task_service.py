from __future__ import annotations

import json
from typing import Any

from backend.tenant.service import tenant_conn


VALID_PRIORITIES = {"LOW", "NORMAL", "HIGH", "URGENT"}
VALID_STATUSES = {"OPEN", "IN_PROGRESS", "COMPLETED", "CANCELLED"}


def _text(value: Any, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    return value[:max_len] if max_len else value


def normalize_task(data: dict[str, Any], partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}

    if not partial or "title" in data:
        title = _text(data.get("title"), 220)
        if not title:
            raise ValueError("Task title is required.")
        out["title"] = title

    for key, limit in [
        ("description", None),
        ("related_type", 40),
    ]:
        if not partial or key in data:
            out[key] = _text(data.get(key), limit)

    if not partial or "related_id" in data:
        out["related_id"] = data.get("related_id") or None

    if not partial or "assigned_to" in data:
        out["assigned_to"] = data.get("assigned_to") or None

    if not partial or "priority" in data:
        priority = (_text(data.get("priority"), 20) or "NORMAL").upper()
        if priority not in VALID_PRIORITIES:
            raise ValueError("Invalid task priority.")
        out["priority"] = priority

    if not partial or "status" in data:
        status = (_text(data.get("status"), 30) or "OPEN").upper()
        if status not in VALID_STATUSES:
            raise ValueError("Invalid task status.")
        out["status"] = status

    if not partial or "due_at" in data:
        out["due_at"] = data.get("due_at") or None

    return out


def list_tasks(
    tenant: dict[str, Any],
    *,
    q: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    limit: int = 300,
) -> list[dict[str, Any]]:
    clauses = ["1=1"]
    params: list[Any] = []

    if q:
        term = f"%{q.strip()}%"
        clauses.append("(title ILIKE %s OR description ILIKE %s OR related_type ILIKE %s)")
        params.extend([term, term, term])

    if status:
        clauses.append("status=%s")
        params.append(status.upper())

    if priority:
        clauses.append("priority=%s")
        params.append(priority.upper())

    safe_limit = max(1, min(int(limit or 300), 500))
    params.append(safe_limit)

    with tenant_conn(tenant) as conn:
        return list(conn.execute(
            f"""
            SELECT
                id,title,description,related_type,related_id,assigned_to,
                priority,due_at,status,created_by,created_at,updated_at
            FROM tasks
            WHERE {' AND '.join(clauses)}
            ORDER BY
                CASE status WHEN 'OPEN' THEN 1 WHEN 'IN_PROGRESS' THEN 2 WHEN 'COMPLETED' THEN 3 ELSE 4 END,
                due_at NULLS LAST,
                updated_at DESC
            LIMIT %s
            """,
            tuple(params),
        ).fetchall())


def get_task(tenant: dict[str, Any], task_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        return conn.execute(
            """
            SELECT
                id,title,description,related_type,related_id,assigned_to,
                priority,due_at,status,created_by,created_at,updated_at
            FROM tasks
            WHERE id=%s
            LIMIT 1
            """,
            (task_id,),
        ).fetchone()


def task_stats(tenant: dict[str, Any]) -> dict[str, int]:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE status IN ('OPEN','IN_PROGRESS')) AS open,
                COUNT(*) FILTER (WHERE status='IN_PROGRESS') AS in_progress,
                COUNT(*) FILTER (WHERE status='COMPLETED') AS completed,
                COUNT(*) FILTER (
                    WHERE status IN ('OPEN','IN_PROGRESS')
                      AND due_at IS NOT NULL
                      AND due_at < NOW()
                ) AS overdue
            FROM tasks
            """
        ).fetchone()

    return {k: int(row[k] or 0) for k in ("open", "in_progress", "completed", "overdue")}


def create_task(
    tenant: dict[str, Any],
    user_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    values = normalize_task(data)
    columns = list(values.keys()) + ["created_by"]
    params = list(values.values()) + [user_id]
    placeholders = ",".join(["%s"] * len(columns))

    with tenant_conn(tenant) as conn:
        row = conn.execute(
            f"""
            INSERT INTO tasks ({','.join(columns)})
            VALUES ({placeholders})
            RETURNING id
            """,
            tuple(params),
        ).fetchone()

        task_id = str(row["id"])
        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'TASK_CREATED',%s::jsonb)
            """,
            (
                user_id,
                json.dumps({"task_id": task_id, "title": values["title"]}),
            ),
        )

    return get_task(tenant, task_id)


def update_task(
    tenant: dict[str, Any],
    user_id: str,
    task_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    if not get_task(tenant, task_id):
        raise ValueError("Task not found.")

    values = normalize_task(data, partial=True)
    if not values:
        return get_task(tenant, task_id)

    sets = [f"{key}=%s" for key in values.keys()]
    params = list(values.values()) + [task_id]

    with tenant_conn(tenant) as conn:
        conn.execute(
            f"UPDATE tasks SET {','.join(sets)}, updated_at=NOW() WHERE id=%s",
            tuple(params),
        )
        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'TASK_UPDATED',%s::jsonb)
            """,
            (user_id, json.dumps({"task_id": str(task_id)})),
        )

    return get_task(tenant, task_id)


def update_task_status(
    tenant: dict[str, Any],
    user_id: str,
    task_id: str,
    status: str,
) -> dict[str, Any]:
    clean = (_text(status, 30) or "").upper()
    if clean not in VALID_STATUSES:
        raise ValueError("Invalid task status.")
    if not get_task(tenant, task_id):
        raise ValueError("Task not found.")

    with tenant_conn(tenant) as conn:
        conn.execute(
            "UPDATE tasks SET status=%s,updated_at=NOW() WHERE id=%s",
            (clean, task_id),
        )
        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'TASK_STATUS_CHANGED',%s::jsonb)
            """,
            (user_id, json.dumps({"task_id": str(task_id), "status": clean})),
        )

    return get_task(tenant, task_id)
