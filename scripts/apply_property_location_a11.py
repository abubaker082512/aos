from __future__ import annotations

import argparse
import sys
from pathlib import Path


PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(
        0,
        str(PROJECT_ROOT),
    )


from backend.core.config import ROOT
from backend.tenant import service


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Apply AgentOS A11 property location/map requirements."
        )
    )

    parser.add_argument(
        "--tenant",
        required=True,
        help="Tenant slug, e.g. apex",
    )

    args = parser.parse_args()

    tenant = service.ensure_workspace_ready(
        service.get_tenant_by_slug(
            args.tenant
        )
    )

    sql = (
        ROOT
        / "database"
        / "tenant_templates"
        / "property_location_a11.sql"
    ).read_text(
        encoding="utf-8"
    )

    with service.tenant_conn(
        tenant
    ) as conn:
        conn.execute(
            sql
        )

        row = conn.execute(
            """
            SELECT
                COUNT(*)::int AS total,
                COUNT(*) FILTER(
                    WHERE latitude IS NOT NULL
                      AND longitude IS NOT NULL
                )::int AS with_coordinates
            FROM properties
            """
        ).fetchone()

    print("")
    print(
        "A11 property location schema applied successfully."
    )
    print(
        f"Tenant: {tenant['business_name']} ({tenant['slug']})"
    )
    print(
        f"Properties: {row['with_coordinates']}/{row['total']} "
        "have coordinates."
    )
    print("")
    print(
        "Existing missing coordinates were populated with demo/test "
        "points near their area. Replace them with real listing coordinates "
        "before production."
    )


if __name__ == "__main__":
    main()
