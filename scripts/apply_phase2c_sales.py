import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse

from backend.core.config import ROOT
from backend.tenant import service


def main():
    parser = argparse.ArgumentParser(description="Apply AgentOS Phase 2C sales schema to an existing Real Estate tenant.")
    parser.add_argument("--tenant", required=True, help="Tenant slug, for example apex")
    args = parser.parse_args()

    tenant = service.get_tenant_by_slug(args.tenant)
    tenant = service.ensure_workspace_ready(tenant)
    if tenant.get("industry_code") != "real_estate":
        raise SystemExit("Phase 2C sales migration is only for real_estate tenants.")

    schema_path = ROOT / "database" / "tenant_templates" / "real_estate_phase2c.sql"
    if not schema_path.exists():
        raise SystemExit(f"Schema not found: {schema_path}")

    with service.tenant_conn(tenant) as conn:
        conn.execute(schema_path.read_text(encoding="utf-8"))

    print("Phase 2C sales schema applied successfully.")
    print(f"Tenant:   {tenant['business_name']} ({tenant['slug']})")
    print(f"Database: {tenant['database_name']}")
    print()
    print(f"Leads:    http://127.0.0.1:8000/t/{tenant['slug']}/leads")
    print(f"Pipeline: http://127.0.0.1:8000/t/{tenant['slug']}/pipeline")
    print(f"Viewings: http://127.0.0.1:8000/t/{tenant['slug']}/viewings")


if __name__ == "__main__":
    main()
