
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.core.config import ROOT
from backend.core.db import master_conn
from backend.brain.provider_config import (
    get_provider_config,
    save_provider_config,
)
from backend.tenant import service as tenant_service


def main():
    parser = argparse.ArgumentParser(
        description="Apply AgentOS Phase 2G multi-tenant Brain foundation."
    )
    parser.add_argument(
        "--tenant",
        required=True,
        help="Existing tenant slug, e.g. apex",
    )
    args = parser.parse_args()

    sql = (
        ROOT
        / "database"
        / "master"
        / "phase2g_brain_provider.sql"
    ).read_text(encoding="utf-8")

    with master_conn() as conn:
        conn.execute(sql)

    tenant = tenant_service.get_tenant_by_slug(
        args.tenant
    )

    if not tenant:
        raise SystemExit(
            f"Tenant not found: {args.tenant}"
        )

    # Read existing legacy configuration before writing Master.
    current = get_provider_config(
        tenant,
        include_secret=True,
    )

    save_provider_config(
        tenant,
        {
            "provider": current.get("provider"),
            "model": current.get("model"),
            "endpoint": current.get("endpoint"),
            "api_key": current.get("api_key"),
            "temperature": current.get("temperature", 0.35),
            "enabled": current.get("enabled", True),
        },
        allow_locked_update=True,
    )

    with master_conn() as conn:
        conn.execute(
            """
            INSERT INTO tenant_brain_policies(tenant_id)
            VALUES(%s)
            ON CONFLICT(tenant_id) DO NOTHING
            """,
            (tenant["id"],),
        )

    print("")
    print("Phase 2G Brain foundation applied successfully.")
    print("")
    print(f"Tenant:   {tenant['business_name']}")
    print(f"Provider: {current.get('provider')}")
    print(f"Model:    {current.get('model')}")
    print("")
    print("Provider configuration now lives in Master DB.")
    print("Tenant business data and Brain memory remain in the tenant DB.")


if __name__ == "__main__":
    main()
