from __future__ import annotations

import argparse
import sys

PROJECT_ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.core.config import ROOT
from backend.tenant import service


def main():
    parser = argparse.ArgumentParser(description="Apply the AgentOS Campaigns schema to an existing tenant workspace.")
    parser.add_argument("--tenant", required=True, help="Existing tenant slug")
    args = parser.parse_args()
    tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(args.tenant))
    access_sql = (ROOT / "database" / "tenant_templates" / "access_control.sql").read_text(encoding="utf-8")
    sql = (ROOT / "database" / "tenant_templates" / "campaigns.sql").read_text(encoding="utf-8")
    with service.tenant_conn(tenant) as conn:
        conn.execute(access_sql)
        conn.execute(sql)
    print(f"Campaigns schema applied for {tenant['business_name']} ({tenant['slug']}).")
    print(f"Open: http://127.0.0.1:8000/t/{tenant['slug']}/campaigns")


if __name__ == "__main__":
    main()
