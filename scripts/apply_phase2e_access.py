from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.core.config import ROOT
from backend.core.db import master_conn
from backend.tenant import service


def main():
    parser = argparse.ArgumentParser(description="Apply AgentOS Phase 2E RBAC and tenant access schema.")
    parser.add_argument("--tenant", required=True, help="Existing tenant slug, e.g. apex")
    args = parser.parse_args()

    master_sql = (ROOT / "database" / "master" / "phase2e_access.sql").read_text(encoding="utf-8")
    with master_conn() as conn:
        conn.execute(master_sql)

    tenant = service.get_tenant_by_slug(args.tenant)
    tenant = service.ensure_workspace_ready(tenant)

    tenant_sql = (ROOT / "database" / "tenant_templates" / "access_control.sql").read_text(encoding="utf-8")
    with service.tenant_conn(tenant) as conn:
        conn.execute(tenant_sql)

    print("")
    print("Phase 2E RBAC + access schema applied successfully.")
    print("")
    print(f"Tenant: {tenant['business_name']} ({tenant['slug']})")
    print("")
    print(f"Users: http://127.0.0.1:8000/t/{tenant['slug']}/users")
    print(f"Roles: http://127.0.0.1:8000/t/{tenant['slug']}/roles")


if __name__ == "__main__":
    main()
