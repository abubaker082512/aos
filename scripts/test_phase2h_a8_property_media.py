from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

import httpx


PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]

if str(
    PROJECT_ROOT
) not in sys.path:
    sys.path.insert(
        0,
        str(
            PROJECT_ROOT
        ),
    )

from backend.tenant import service as tenant_service
from backend.tenant.service import tenant_conn


def require(
    label,
    condition,
):
    if not condition:
        raise AssertionError(
            label
        )


def check(
    label,
    actual,
    expected,
):
    if actual != expected:
        raise AssertionError(
            f"{label}: expected {expected!r}, got {actual!r}"
        )


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--tenant",
        default="apex",
    )

    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )

    args = parser.parse_args()

    tenant = (
        tenant_service
        .ensure_workspace_ready(
            tenant_service
            .get_tenant_by_slug(
                args.tenant
            )
        )
    )

    suffix = (
        uuid.uuid4()
        .hex[:8]
        .upper()
    )

    reference = (
        f"A8-MEDIA-{suffix}"
    )

    property_id = None

    with tenant_conn(
        tenant
    ) as conn:
        row = conn.execute(
            """
            INSERT INTO properties(
                reference_number,
                title,
                description,
                purpose,
                property_type,
                area,
                community,
                building,
                bedrooms,
                bathrooms,
                price,
                currency,
                size,
                size_unit,
                furnishing,
                status,
                source,
                created_at,
                updated_at
            )
            VALUES(
                %s,
                'A8 Media Test Apartment',
                'Temporary A8 grounded media test.',
                'RENT',
                'apartment',
                'Dubai Marina',
                'Dubai Marina',
                'A8 Media Tower',
                2,
                2,
                125000,
                'AED',
                1200,
                'sqft',
                'FURNISHED',
                'ACTIVE',
                'SYSTEM_TEST',
                NOW(),
                NOW()
            )
            RETURNING id
            """,
            (
                reference,
            ),
        ).fetchone()

        property_id = str(
            row[
                "id"
            ]
        )

        conn.execute(
            """
            INSERT INTO property_media(
                property_id,
                media_type,
                file_url,
                caption,
                display_order
            )
            VALUES
                (%s,'IMAGE',%s,'Living room',1),
                (%s,'IMAGE',%s,'Bedroom',2),
                (%s,'FLOORPLAN',%s,'Floorplan',3)
            """,
            (
                property_id,
                (
                    "/media/test/"
                    f"{reference}/living.jpg"
                ),
                property_id,
                (
                    "/media/test/"
                    f"{reference}/bedroom.jpg"
                ),
                property_id,
                (
                    "/media/test/"
                    f"{reference}/floorplan.pdf"
                ),
            ),
        )

    root = (
        args.base_url.rstrip("/")
        + f"/t/{args.tenant}/api/website-brain"
    )

    try:
        with httpx.Client(
            timeout=180.0
        ) as client:
            created = client.post(
                root + "/session",
                json={},
            )

            created.raise_for_status()

            session = (
                created.json()
            )

            sid = session[
                "id"
            ]

            headers = {
                "X-AgentOS-Session-Token":
                    session[
                        "session_token"
                    ]
            }

            first = client.post(
                root
                + f"/{sid}/message",
                headers=headers,
                json={
                    "message":
                        "I'm looking for an apartment in Marina."
                },
            )

            first.raise_for_status()

            second = client.post(
                root
                + f"/{sid}/message",
                headers=headers,
                json={
                    "message":
                        "Rent. Two bedroom, around 130k."
                },
            )

            second.raise_for_status()

            result = (
                second.json()
            )

            print("")
            print("SEARCH RESULT")
            print(
                json.dumps(
                    result,
                    indent=2,
                    default=str,
                )
            )

            check(
                "search action",
                result.get(
                    "executed_action"
                ),
                "SEARCH_INVENTORY",
            )

            ui_payload = (
                result.get(
                    "ui_payload"
                )
                or {}
            )

            require(
                "property result cards required",
                bool(
                    ui_payload.get(
                        "cards"
                    )
                ),
            )

            card = next(
                (
                    item
                    for item
                    in ui_payload[
                        "cards"
                    ]
                    if item.get(
                        "reference_number"
                    )
                    == reference
                ),
                None,
            )

            require(
                "temporary property card required",
                card is not None,
            )

            check(
                "media count",
                card.get(
                    "media_count"
                ),
                3,
            )

            require(
                "primary image URL required",
                bool(
                    card.get(
                        "primary_image_url"
                    )
                ),
            )

            media_request = client.post(
                root
                + f"/{sid}/message",
                headers=headers,
                json={
                    "message":
                        "Can I see the pictures?"
                },
            )

            media_request.raise_for_status()

            media_result = (
                media_request.json()
            )

            print("")
            print("MEDIA RESULT")
            print(
                json.dumps(
                    media_result,
                    indent=2,
                    default=str,
                )
            )

            check(
                "media action",
                media_result.get(
                    "executed_action"
                ),
                "SHOW_PROPERTY_MEDIA",
            )

            media_ui = (
                media_result.get(
                    "ui_payload"
                )
                or {}
            )

            check(
                "media UI kind",
                media_ui.get(
                    "kind"
                ),
                "property_media",
            )

            require(
                "media cards required",
                bool(
                    media_ui.get(
                        "cards"
                    )
                ),
            )

            print("")
            print("PASS")
            print(
                "Phase 2H-A8 grounded property media delivery is working."
            )

    finally:
        with tenant_conn(
            tenant
        ) as conn:
            if property_id:
                conn.execute(
                    """
                    DELETE FROM property_media
                    WHERE property_id=%s
                    """,
                    (
                        property_id,
                    ),
                )

                conn.execute(
                    """
                    DELETE FROM properties
                    WHERE id=%s
                    """,
                    (
                        property_id,
                    ),
                )

        print(
            "Temporary A8 media test data removed."
        )


if __name__ == "__main__":
    main()
