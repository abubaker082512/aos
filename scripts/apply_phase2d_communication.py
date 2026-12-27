from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.core.config import ROOT
from backend.tenant import service


def main():
    parser = argparse.ArgumentParser(description="Apply AgentOS Phase 2D Tasks, Conversations + Calls schema.")
    parser.add_argument("--tenant", required=True, help="Tenant slug, e.g. apex")
    args = parser.parse_args()

    tenant = service.get_tenant_by_slug(args.tenant)
    tenant = service.ensure_workspace_ready(tenant)

    access_path = ROOT / "database" / "tenant_templates" / "access_control.sql"
    schema_path = ROOT / "database" / "tenant_templates" / "common_phase2d.sql"
    if not access_path.exists():
        raise SystemExit(f"Access schema not found: {access_path}")
    if not schema_path.exists():
        raise SystemExit(f"Schema not found: {schema_path}")

    access_sql = access_path.read_text(encoding="utf-8")
    sql = schema_path.read_text(encoding="utf-8")

    with service.tenant_conn(tenant) as conn:
        conn.execute(access_sql)
        conn.execute(sql)

    print("")
    print("Phase 2D Tasks, Conversations + Calls schema applied successfully.")
    print("")
    print(f"Tenant:   {tenant['business_name']} ({tenant['slug']})")
    print(f"Database: {tenant['database_name']}")
    print("")
    print(f"Tasks:         http://127.0.0.1:8000/t/{tenant['slug']}/tasks")
    print(f"Conversations: http://127.0.0.1:8000/t/{tenant['slug']}/conversations")
    print(f"Inbound calls:  http://127.0.0.1:8000/t/{tenant['slug']}/calls/inbound")
    print(f"Outbound calls: http://127.0.0.1:8000/t/{tenant['slug']}/calls/outbound")
    print(f"Recordings:     http://127.0.0.1:8000/t/{tenant['slug']}/calls/recordings")


if __name__ == "__main__":
    main()
