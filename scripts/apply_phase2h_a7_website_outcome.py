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
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", required=True)
    args = parser.parse_args()

    tenant = service.ensure_workspace_ready(
        service.get_tenant_by_slug(args.tenant)
    )

    sql = (
        ROOT
        / "database"
        / "tenant_templates"
        / "website_brain_phase2h_a7.sql"
    ).read_text(encoding="utf-8")

    with service.tenant_conn(tenant) as conn:
        conn.execute(sql)

    print("")
    print("Phase 2H-A7 Website outcome schema applied successfully.")
    print(f"Tenant:   {tenant['business_name']} ({tenant['slug']})")
    print(f"Database: {tenant['database_name']}")


if __name__ == "__main__":
    main()
