from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.security import hash_password
from backend.tenant.service import get_tenant_by_slug, tenant_conn, ensure_workspace_ready


def main():
    parser = argparse.ArgumentParser(description="Create or reset a Phase 2A tenant owner account.")
    parser.add_argument("--tenant", required=True, help="Tenant workspace slug, e.g. apex")
    parser.add_argument("--name", required=True, help="Owner full name")
    parser.add_argument("--email", required=True, help="Owner login email")
    parser.add_argument("--password", required=True, help="Owner login password")
    args = parser.parse_args()

    if len(args.password) < 8:
        raise SystemExit("Password must contain at least 8 characters.")

    tenant = ensure_workspace_ready(get_tenant_by_slug(args.tenant))
    email = args.email.strip().lower()
    password_hash = hash_password(args.password)

    with tenant_conn(tenant) as conn:
        existing = conn.execute(
            "SELECT id FROM tenant_users WHERE LOWER(email) = %s LIMIT 1",
            (email,),
        ).fetchone()
        if existing:
            row = conn.execute(
                """
                UPDATE tenant_users
                SET full_name=%s, password_hash=%s, role='OWNER', status='ACTIVE'
                WHERE id=%s
                RETURNING id, full_name, email, role, status
                """,
                (args.name.strip(), password_hash, existing["id"]),
            ).fetchone()
            action = "updated"
        else:
            row = conn.execute(
                """
                INSERT INTO tenant_users(full_name,email,password_hash,role,status)
                VALUES(%s,%s,%s,'OWNER','ACTIVE')
                RETURNING id, full_name, email, role, status
                """,
                (args.name.strip(), email, password_hash),
            ).fetchone()
            action = "created"

    print(f"Tenant owner {action} successfully.")
    print(f"Workspace: http://127.0.0.1:8000/t/{tenant['slug']}/login")
    print(f"Email: {row['email']}")
    print(f"Role: {row['role']}")


if __name__ == "__main__":
    main()
