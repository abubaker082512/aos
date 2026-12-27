from __future__ import annotations

from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row

from backend.core.db import master_conn
from backend.core.security import decrypt_secret, verify_password


def get_tenant_by_slug(slug: str) -> dict[str, Any] | None:
    clean_slug = (slug or "").strip().lower()
    if not clean_slug:
        return None

    with master_conn() as conn:
        return conn.execute(
            """
            SELECT
                t.id, t.slug, t.business_name, t.industry_code,
                to_jsonb(t)->>'logo_url' AS logo_url,
                i.display_name AS industry_name,
                t.owner_name, t.owner_email, t.owner_phone,
                t.company_email, t.company_phone, t.country, t.city, t.timezone,
                t.plan_code, p.name AS plan_name,
                p.tenant_user_limit AS plan_user_limit,
                t.user_limit_override,
                COALESCE(t.user_limit_override,p.tenant_user_limit) AS user_limit,
                t.status, t.database_status,
                d.database_name, d.database_host, d.database_port, d.database_user,
                d.database_password_cipher, d.status AS db_record_status
            FROM platform_tenants t
            JOIN industry_catalog i ON i.code = t.industry_code
            JOIN subscription_plans p ON p.code = t.plan_code
            LEFT JOIN tenant_databases d ON d.tenant_id = t.id
            WHERE t.slug = %s
            LIMIT 1
            """,
            (clean_slug,),
        ).fetchone()


def ensure_workspace_ready(tenant: dict[str, Any] | None) -> dict[str, Any]:
    if not tenant:
        raise ValueError("Workspace not found.")
    if tenant["status"] != "ACTIVE":
        raise ValueError("This workspace is not active.")
    if tenant["database_status"] != "READY" or tenant.get("db_record_status") != "READY":
        raise ValueError("This workspace database is not ready yet.")
    if not tenant.get("database_password_cipher"):
        raise ValueError("Workspace database credentials are missing.")
    return tenant


@contextmanager
def tenant_conn(tenant: dict[str, Any]):
    ready = ensure_workspace_ready(tenant)
    password = decrypt_secret(ready["database_password_cipher"])
    conn = psycopg.connect(
        host=ready["database_host"], port=ready["database_port"],
        dbname=ready["database_name"], user=ready["database_user"],
        password=password, row_factory=dict_row,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def authenticate_user(tenant: dict[str, Any], email: str, password: str) -> dict[str, Any] | None:
    clean_email = (email or "").strip().lower()
    if not clean_email or not password:
        return None
    with tenant_conn(tenant) as conn:
        user = conn.execute(
            "SELECT id,full_name,email,password_hash,role,status,created_at FROM tenant_users WHERE LOWER(email)=%s LIMIT 1",
            (clean_email,),
        ).fetchone()
    if not user or user["status"] != "ACTIVE" or not user.get("password_hash"):
        return None
    return user if verify_password(password, user["password_hash"]) else None


def get_user(tenant: dict[str, Any], user_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT
                u.id,u.full_name,u.email,u.role,u.role_id,u.status,u.created_at,u.updated_at,
                COALESCE(r.code,u.role) AS role_code,
                COALESCE(r.name,u.role) AS role_name
            FROM tenant_users u
            LEFT JOIN roles r ON r.id=u.role_id
            WHERE u.id=%s
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()

        if not row:
            return None

        user = dict(row)
        user["permissions"] = [
            x["permission_code"]
            for x in conn.execute(
                """
                SELECT rp.permission_code
                FROM role_permissions rp
                WHERE rp.role_id=%s
                ORDER BY rp.permission_code
                """,
                (user.get("role_id"),),
            ).fetchall()
        ] if user.get("role_id") else []

        return user


def user_has_permission(user: dict[str, Any], permission_code: str) -> bool:
    if not user:
        return False
    if str(user.get("role_code") or user.get("role") or "").upper() == "OWNER":
        return True
    return permission_code in set(user.get("permissions") or [])


def permission_for_request(method: str, path: str) -> str | None:
    method = (method or "GET").upper()
    clean = path.lower()

    if "/api/auth/" in clean or clean.endswith("/login"):
        return None

    if "/users" in clean or "/api/users" in clean:
        return "users.view" if method == "GET" else "users.manage"

    if "/roles" in clean or "/api/roles" in clean or "/api/permissions" in clean:
        return "roles.view" if method == "GET" else "roles.manage"

    if "/property-import" in clean:
        if method == "GET":
            return "properties.view"
        return "properties.manage"

    if "/properties" in clean:
        return "properties.view" if method == "GET" else "properties.manage"

    if "/pipeline" in clean:
        return "pipeline.view" if method == "GET" else "pipeline.manage"

    if "/leads" in clean:
        return "leads.view" if method == "GET" else "leads.manage"

    if "/viewings" in clean or "/viewing-options" in clean:
        return "viewings.view" if method == "GET" else "viewings.manage"

    if "/brain-viewing-requests" in clean:
        return "viewings.view" if method == "GET" else "viewings.manage"

    if "/conversations" in clean:
        return "conversations.view" if method == "GET" else "conversations.manage"

    if "/call-recordings" in clean or clean.endswith("/calls/recordings"):
        return "call_recordings.view" if method == "GET" else "call_recordings.manage"

    if "/calls" in clean:
        return "calls.view" if method == "GET" else "calls.manage"

    if "/voice-test" in clean:
        return "calls.view" if method == "GET" else "calls.manage"

    if "/brain-conversations" in clean:
        return "conversations.view" if method == "GET" else "conversations.manage"

    if "/tasks" in clean:
        return "tasks.view" if method == "GET" else "tasks.manage"

    if "/campaigns" in clean:
        if "/approve" in clean or "/reject" in clean:
            return "campaigns.approve"
        if method != "GET" and (clean.endswith("/submit") or clean.endswith("/api/campaigns") or "/audiences/" in clean):
            return "campaigns.submit"
        return "campaigns.view" if method == "GET" else "campaigns.manage"

    if "/brain" in clean:
        if "/settings" in clean and method != "GET":
            return "brain.manage"
        return "brain.view"

    if "/api/dashboard/" in clean or clean.rstrip("/").endswith("/dashboard"):
        return "dashboard.view"

    return "dashboard.view" if method == "GET" and "/t/" in clean else None


def _table_exists(conn, table_name: str) -> bool:
    return bool(conn.execute("SELECT to_regclass(%s) IS NOT NULL AS exists", (f"public.{table_name}",)).fetchone()["exists"])


def dashboard_stats(tenant: dict[str, Any]) -> dict[str, Any]:
    with tenant_conn(tenant) as conn:
        users = conn.execute("SELECT COUNT(*) AS count FROM tenant_users WHERE status='ACTIVE'").fetchone()["count"]
        settings_count = conn.execute("SELECT COUNT(*) AS count FROM tenant_settings").fetchone()["count"]

        properties = 0
        active_leads = 0
        viewings = 0

        if _table_exists(conn, "properties"):
            properties = conn.execute("SELECT COUNT(*) AS count FROM properties WHERE status <> 'ARCHIVED'").fetchone()["count"]

        if _table_exists(conn, "leads"):
            active_leads = conn.execute("SELECT COUNT(*) AS count FROM leads WHERE status='ACTIVE'").fetchone()["count"]

        if _table_exists(conn, "viewings"):
            viewings = conn.execute(
                "SELECT COUNT(*) AS count FROM viewings WHERE scheduled_at >= NOW() AND status IN ('PROPOSED','CONFIRMED')"
            ).fetchone()["count"]

        conversations = 0
        open_tasks = 0

        if _table_exists(conn, "conversations"):
            conversations = conn.execute(
                "SELECT COUNT(*) AS count FROM conversations WHERE status IN ('OPEN','PENDING')"
            ).fetchone()["count"]

        if _table_exists(conn, "tasks"):
            open_tasks = conn.execute(
                "SELECT COUNT(*) AS count FROM tasks WHERE status IN ('OPEN','IN_PROGRESS')"
            ).fetchone()["count"]

    return {
        "active_users": int(users or 0),
        "configured_settings": int(settings_count or 0),
        "properties": int(properties or 0),
        "active_leads": int(active_leads or 0),
        "viewings": int(viewings or 0),
        "conversations": int(conversations or 0),
        "open_tasks": int(open_tasks or 0),
        "phase": "2F",
    }
