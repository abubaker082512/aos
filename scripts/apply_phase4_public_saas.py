"""Idempotent migration & user directory backfill for Phase 4 Public SaaS."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.db import master_conn
from backend.tenant import service as tenant_service


def apply_migration() -> dict[str, int]:
    sql_path = ROOT / "database" / "master" / "phase4_public_saas.sql"
    sql_text = sql_path.read_text(encoding="utf-8")

    with master_conn() as conn:
        conn.execute(sql_text)
        tenants = conn.execute(
            """
            SELECT slug
            FROM platform_tenants
            WHERE status = 'ACTIVE' AND database_status = 'READY'
            ORDER BY created_at ASC
            """
        ).fetchall()

    synced_tenants = 0
    synced_users = 0

    for t_row in tenants:
        tenant = tenant_service.get_tenant_by_slug(t_row["slug"])
        if not tenant:
            continue
        try:
            with tenant_service.tenant_conn(tenant) as tconn:
                users = tconn.execute(
                    """
                    SELECT u.id, u.full_name, u.email, u.status,
                           COALESCE(r.code, u.role, 'AGENT') AS role_code
                    FROM tenant_users u
                    LEFT JOIN roles r ON r.id = u.role_id
                    """
                ).fetchall()
        except Exception as exc:
            print(f"[WARN] Skipping directory sync for {t_row['slug']}: {exc}")
            continue

        with master_conn() as mconn:
            for u in users:
                email_lower = str(u.get("email") or "").strip().lower()
                if not email_lower:
                    continue
                mconn.execute(
                    """
                    INSERT INTO platform_user_directory(
                        email_lower, tenant_id, tenant_user_id, full_name, role_code, status, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (email_lower, tenant_id) DO UPDATE SET
                        tenant_user_id = EXCLUDED.tenant_user_id,
                        full_name = EXCLUDED.full_name,
                        role_code = EXCLUDED.role_code,
                        status = EXCLUDED.status,
                        updated_at = NOW()
                    """,
                    (
                        email_lower,
                        tenant["id"],
                        u["id"],
                        u.get("full_name"),
                        str(u.get("role_code") or "AGENT").upper(),
                        str(u.get("status") or "ACTIVE").upper(),
                    ),
                )
                synced_users += 1
        synced_tenants += 1

    print(
        f"Phase 4 schema applied. Backfilled {synced_users} user(s) across {synced_tenants} ready tenant(s)."
    )
    return {"synced_tenants": synced_tenants, "synced_users": synced_users}


if __name__ == "__main__":
    apply_migration()
