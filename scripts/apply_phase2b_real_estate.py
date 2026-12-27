import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import argparse
import psycopg

from backend.core.config import ROOT
from backend.tenant.service import get_tenant_by_slug, ensure_workspace_ready, tenant_conn


def main():
    parser = argparse.ArgumentParser(description="Apply AgentOS Phase 2B Real Estate schema to an existing tenant database.")
    parser.add_argument("--tenant", required=True, help="Tenant workspace slug, for example apex")
    args = parser.parse_args()

    tenant = ensure_workspace_ready(get_tenant_by_slug(args.tenant))
    if tenant["industry_code"] != "real_estate":
        raise SystemExit(f"Tenant '{tenant['slug']}' is not a real_estate workspace.")

    schema_path: Path = ROOT / "database" / "tenant_templates" / "real_estate.sql"
    if not schema_path.exists():
        raise SystemExit(f"Schema not found: {schema_path}")

    with tenant_conn(tenant) as conn:
        conn.execute(schema_path.read_text(encoding="utf-8"))

    print("Phase 2B Real Estate schema applied successfully.")
    print(f"Tenant:   {tenant['business_name']} ({tenant['slug']})")
    print(f"Database: {tenant['database_name']}")
    print(f"Open:     http://127.0.0.1:8000/t/{tenant['slug']}/properties")


if __name__ == "__main__":
    main()
