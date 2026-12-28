from __future__ import annotations

import json
import re
from typing import Any

from backend.core.security import hash_password
from backend.tenant.service import tenant_conn

ROLE_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,39}$")


def list_permissions(tenant: dict[str, Any]) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        return list(conn.execute(
            """
            SELECT code,module,name,description
            FROM permissions
            ORDER BY module,name
            """
        ).fetchall())


def list_roles(tenant: dict[str, Any]) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            """
            SELECT
                r.id,r.code,r.name,r.description,r.is_system,r.status,
                COUNT(DISTINCT rp.permission_code)::int AS permission_count,
                COUNT(DISTINCT u.id)::int AS user_count
            FROM roles r
            LEFT JOIN role_permissions rp ON rp.role_id=r.id
            LEFT JOIN tenant_users u ON u.role_id=r.id AND u.status='ACTIVE'
            GROUP BY r.id
            ORDER BY r.is_system DESC,r.name
            """
        ).fetchall()
    return list(rows)


def get_role(tenant: dict[str, Any], role_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT id,code,name,description,is_system,status
            FROM roles
            WHERE id=%s
            LIMIT 1
            """,
            (role_id,),
        ).fetchone()

        if not row:
            return None

        role = dict(row)
        role["permissions"] = [
            x["permission_code"]
            for x in conn.execute(
                """
                SELECT permission_code
                FROM role_permissions
                WHERE role_id=%s
                ORDER BY permission_code
                """,
                (role_id,),
            ).fetchall()
        ]
        return role


def create_role(
    tenant: dict[str, Any],
    actor_user_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("Role name is required.")

    raw_code = str(data.get("code") or name).strip().upper()
    code = re.sub(r"[^A-Z0-9]+", "_", raw_code).strip("_")[:40]

    if not ROLE_CODE_RE.match(code):
        raise ValueError("Role code must contain letters, numbers or underscores.")

    description = str(data.get("description") or "").strip() or None
    permissions = sorted(set(data.get("permissions") or []))

    with tenant_conn(tenant) as conn:
        valid = {
            x["code"]
            for x in conn.execute(
                "SELECT code FROM permissions"
            ).fetchall()
        }

        invalid = [p for p in permissions if p not in valid]
        if invalid:
            raise ValueError(f"Invalid permissions: {', '.join(invalid)}")

        row = conn.execute(
            """
            INSERT INTO roles(code,name,description,is_system,status)
            VALUES(%s,%s,%s,FALSE,'ACTIVE')
            RETURNING id
            """,
            (code, name, description),
        ).fetchone()

        role_id = str(row["id"])

        for permission in permissions:
            conn.execute(
                """
                INSERT INTO role_permissions(role_id,permission_code)
                VALUES(%s,%s)
                ON CONFLICT DO NOTHING
                """,
                (role_id, permission),
            )

        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'ROLE_CREATED',%s::jsonb)
            """,
            (
                actor_user_id,
                json.dumps({"role_id": role_id, "code": code}),
            ),
        )

    return get_role(tenant, role_id)


def update_role(
    tenant: dict[str, Any],
    actor_user_id: str,
    role_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    current = get_role(tenant, role_id)
    if not current:
        raise ValueError("Role not found.")

    if current["is_system"]:
        raise ValueError("System roles cannot be modified.")

    name = str(data.get("name") or current["name"]).strip()
    description = str(data.get("description") or "").strip() or None
    permissions = sorted(set(data.get("permissions") or []))

    with tenant_conn(tenant) as conn:
        valid = {
            x["code"]
            for x in conn.execute("SELECT code FROM permissions").fetchall()
        }
        invalid = [p for p in permissions if p not in valid]
        if invalid:
            raise ValueError(f"Invalid permissions: {', '.join(invalid)}")

        conn.execute(
            """
            UPDATE roles
            SET name=%s,description=%s,updated_at=NOW()
            WHERE id=%s
            """,
            (name, description, role_id),
        )

        conn.execute("DELETE FROM role_permissions WHERE role_id=%s", (role_id,))

        for permission in permissions:
            conn.execute(
                """
                INSERT INTO role_permissions(role_id,permission_code)
                VALUES(%s,%s)
                """,
                (role_id, permission),
            )

        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'ROLE_UPDATED',%s::jsonb)
            """,
            (actor_user_id, json.dumps({"role_id": str(role_id)})),
        )

    return get_role(tenant, role_id)


def access_summary(tenant: dict[str, Any]) -> dict[str, Any]:
    limit = tenant.get("user_limit")

    with tenant_conn(tenant) as conn:
        active_users = int(conn.execute(
            "SELECT COUNT(*)::int AS count FROM tenant_users WHERE status='ACTIVE'"
        ).fetchone()["count"] or 0)

        total_users = int(conn.execute(
            "SELECT COUNT(*)::int AS count FROM tenant_users"
        ).fetchone()["count"] or 0)

    return {
        "active_users": active_users,
        "total_users": total_users,
        "user_limit": limit,
        "remaining": None if limit is None else max(int(limit) - active_users, 0),
    }


def list_users(tenant: dict[str, Any]) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        return list(conn.execute(
            """
            SELECT
                u.id,u.full_name,u.email,u.status,u.created_at,u.updated_at,
                COALESCE(r.code,u.role) AS role_code,
                COALESCE(r.name,u.role) AS role_name,
                r.id AS role_id
            FROM tenant_users u
            LEFT JOIN roles r ON r.id=u.role_id
            ORDER BY
                CASE WHEN COALESCE(r.code,u.role)='OWNER' THEN 0 ELSE 1 END,
                u.full_name
            """
        ).fetchall())


def _active_user_count(conn) -> int:
    return int(conn.execute(
        "SELECT COUNT(*)::int AS count FROM tenant_users WHERE status='ACTIVE'"
    ).fetchone()["count"] or 0)


def create_user(
    tenant: dict[str, Any],
    actor_user_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    full_name = str(data.get("full_name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    role_id = data.get("role_id")
    status = str(data.get("status") or "ACTIVE").upper()

    if not full_name:
        raise ValueError("Full name is required.")
    if not email or "@" not in email:
        raise ValueError("Valid email is required.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if not role_id:
        raise ValueError("Role is required.")
    if status not in {"ACTIVE", "INACTIVE"}:
        raise ValueError("Invalid user status.")

    limit = tenant.get("user_limit")

    with tenant_conn(tenant) as conn:
        if status == "ACTIVE" and limit is not None and _active_user_count(conn) >= int(limit):
            raise ValueError(
                f"User limit reached. This workspace allows {limit} active users."
            )

        role = conn.execute(
            """
            SELECT id,code,name,status
            FROM roles
            WHERE id=%s
            LIMIT 1
            """,
            (role_id,),
        ).fetchone()

        if not role or role["status"] != "ACTIVE":
            raise ValueError("Selected role is not available.")

        if role["code"] == "OWNER":
            raise ValueError("Additional Owner users cannot be created from the tenant workspace.")

        if conn.execute(
            "SELECT 1 FROM tenant_users WHERE LOWER(email)=%s",
            (email,),
        ).fetchone():
            raise ValueError("A user with this email already exists.")

        row = conn.execute(
            """
            INSERT INTO tenant_users(
                full_name,email,password_hash,role,role_id,status,created_at,updated_at
            )
            VALUES(%s,%s,%s,%s,%s,%s,NOW(),NOW())
            RETURNING id
            """,
            (
                full_name,
                email,
                hash_password(password),
                role["code"],
                role_id,
                status,
            ),
        ).fetchone()

        user_id = str(row["id"])

        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'USER_CREATED',%s::jsonb)
            """,
            (
                actor_user_id,
                json.dumps({
                    "created_user_id": user_id,
                    "email": email,
                    "role": role["code"],
                }),
            ),
        )

    out_user = next(x for x in list_users(tenant) if str(x["id"]) == user_id)
    try:
        from backend.website import auth_service
        auth_service.upsert_directory_entry(
            tenant_id=str(tenant["id"]),
            tenant_user_id=user_id,
            email=email,
            full_name=full_name,
            role_code=str(out_user.get("role_code") or "AGENT"),
            status=status,
        )
    except Exception:
        pass
    return out_user


def update_user(
    tenant: dict[str, Any],
    actor_user_id: str,
    target_user_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    with tenant_conn(tenant) as conn:
        current = conn.execute(
            """
            SELECT
                u.*,COALESCE(r.code,u.role) AS role_code
            FROM tenant_users u
            LEFT JOIN roles r ON r.id=u.role_id
            WHERE u.id=%s
            LIMIT 1
            """,
            (target_user_id,),
        ).fetchone()

        if not current:
            raise ValueError("User not found.")

        if current["role_code"] == "OWNER":
            raise ValueError("Owner access is managed by the Platform Super Admin.")

        new_status = str(data.get("status") or current["status"]).upper()
        role_id = data.get("role_id") or current.get("role_id")
        full_name = str(data.get("full_name") or current["full_name"]).strip()

        if new_status not in {"ACTIVE", "INACTIVE"}:
            raise ValueError("Invalid user status.")

        if current["status"] != "ACTIVE" and new_status == "ACTIVE":
            limit = tenant.get("user_limit")
            if limit is not None and _active_user_count(conn) >= int(limit):
                raise ValueError(
                    f"User limit reached. This workspace allows {limit} active users."
                )

        role = conn.execute(
            "SELECT id,code,name,status FROM roles WHERE id=%s",
            (role_id,),
        ).fetchone()

        if not role or role["status"] != "ACTIVE":
            raise ValueError("Selected role is not available.")
        if role["code"] == "OWNER":
            raise ValueError("Owner role cannot be assigned here.")

        conn.execute(
            """
            UPDATE tenant_users
            SET full_name=%s,role=%s,role_id=%s,status=%s,updated_at=NOW()
            WHERE id=%s
            """,
            (full_name, role["code"], role_id, new_status, target_user_id),
        )

        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'USER_UPDATED',%s::jsonb)
            """,
            (
                actor_user_id,
                json.dumps({
                    "updated_user_id": str(target_user_id),
                    "role": role["code"],
                    "status": new_status,
                }),
            ),
        )

    out_user = next(x for x in list_users(tenant) if str(x["id"]) == str(target_user_id))
    try:
        from backend.website import auth_service
        auth_service.upsert_directory_entry(
            tenant_id=str(tenant["id"]),
            tenant_user_id=str(target_user_id),
            email=str(out_user.get("email") or ""),
            full_name=full_name,
            role_code=str(out_user.get("role_code") or "AGENT"),
            status=new_status,
        )
    except Exception:
        pass
    return out_user


def reset_user_password(
    tenant: dict[str, Any],
    actor_user_id: str,
    target_user_id: str,
    password: str,
) -> None:
    if len(password or "") < 8:
        raise ValueError("Password must be at least 8 characters.")

    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT
                u.id,COALESCE(r.code,u.role) AS role_code
            FROM tenant_users u
            LEFT JOIN roles r ON r.id=u.role_id
            WHERE u.id=%s
            """,
            (target_user_id,),
        ).fetchone()

        if not row:
            raise ValueError("User not found.")

        if row["role_code"] == "OWNER":
            raise ValueError("Owner password is managed by the Platform Super Admin.")

        conn.execute(
            """
            UPDATE tenant_users
            SET password_hash=%s,updated_at=NOW()
            WHERE id=%s
            """,
            (hash_password(password), target_user_id),
        )

        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'USER_PASSWORD_RESET',%s::jsonb)
            """,
            (
                actor_user_id,
                json.dumps({"updated_user_id": str(target_user_id)}),
            ),
        )
