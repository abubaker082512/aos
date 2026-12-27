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
    parser = argparse.ArgumentParser(
        description=(
            "Apply AgentOS Phase 2H-A1 "
            "Inbound Website session schema."
        )
    )

    parser.add_argument(
        "--tenant",
        required=True,
        help="Tenant slug, e.g. apex",
    )

    args = parser.parse_args()

    tenant = service.get_tenant_by_slug(
        args.tenant
    )

    tenant = service.ensure_workspace_ready(
        tenant
    )

    schema_path = (
        ROOT
        / "database"
        / "tenant_templates"
        / "website_brain_phase2h_a1.sql"
    )

    sql = schema_path.read_text(
        encoding="utf-8"
    )

    with service.tenant_conn(
        tenant
    ) as conn:
        conn.execute(
            sql
        )

    print("")
    print(
        "Phase 2H-A1 Website Session schema "
        "applied successfully."
    )
    print("")
    print(
        f"Tenant:   {tenant['business_name']} "
        f"({tenant['slug']})"
    )
    print(
        f"Database: {tenant['database_name']}"
    )
    print("")
    print(
        "Next: register website_brain_router "
        "in backend/main.py and restart."
    )


if __name__ == "__main__":
    main()
