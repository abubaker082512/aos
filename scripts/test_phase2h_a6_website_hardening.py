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

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(
        0,
        str(PROJECT_ROOT),
    )

from backend.tenant import service as tenant_service
from backend.tenant.service import tenant_conn


TEST_PHONE = "+971 50 555 9876"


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


def insert_property(
    tenant,
    *,
    ref: str,
    bedrooms: int,
    price: int,
):
    with tenant_conn(
        tenant
    ) as conn:
        conn.execute(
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
                %s,
                'Temporary A6 regression property.',
                'RENT',
                'apartment',
                'Dubai Marina',
                'Dubai Marina',
                'A6 Test Tower',
                %s,
                2,
                %s,
                'AED',
                1200,
                'sqft',
                'FURNISHED',
                'ACTIVE',
                'SYSTEM_TEST',
                NOW(),
                NOW()
            )
            """,
            (
                ref,
                f"A6 Test {bedrooms} Bedroom Apartment",
                bedrooms,
                price,
            ),
        )


def cleanup(
    tenant,
    refs: list[str],
    lead_id: str | None,
):
    with tenant_conn(
        tenant
    ) as conn:
        if lead_id:
            conn.execute(
                """
                DELETE FROM customer_identity_links
                WHERE lead_id=%s
                """,
                (lead_id,),
            )

            conn.execute(
                """
                UPDATE brain_sessions
                SET linked_lead_id=NULL
                WHERE linked_lead_id=%s
                """,
                (lead_id,),
            )

            conn.execute(
                """
                DELETE FROM leads
                WHERE id=%s
                  AND lead_source='Website Chat'
                """,
                (lead_id,),
            )

        conn.execute(
            """
            DELETE FROM properties
            WHERE reference_number = ANY(%s)
            """,
            (refs,),
        )


def post_message(
    client,
    root,
    session_id,
    headers,
    message,
):
    response = client.post(
        root
        + f"/{session_id}/message",
        headers=headers,
        json={
            "message":
                message
        },
    )

    response.raise_for_status()

    payload = response.json()

    print("")
    print("CUSTOMER:", message)
    print(
        json.dumps(
            payload,
            indent=2,
            default=str,
        )
    )

    return payload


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

    suffix = uuid.uuid4().hex[
        :8
    ].upper()

    ref2 = (
        f"A6-2BR-{suffix}"
    )

    ref3 = (
        f"A6-3BR-{suffix}"
    )

    insert_property(
        tenant,
        ref=ref2,
        bedrooms=2,
        price=125000,
    )

    insert_property(
        tenant,
        ref=ref3,
        bedrooms=3,
        price=140000,
    )

    lead_id = None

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

            session = created.json()

            session_id = (
                session["id"]
            )

            headers = {
                "X-AgentOS-Session-Token":
                    session[
                        "session_token"
                    ]
            }

            # 1. Start business conversation.
            p1 = post_message(
                client,
                root,
                session_id,
                headers,
                "I'm looking for an apartment in Marina.",
            )

            check(
                "first next action",
                p1.get(
                    "next_action"
                ),
                "ASK_QUESTION",
            )

            # 2. Qualify + inventory.
            p2 = post_message(
                client,
                root,
                session_id,
                headers,
                "Rent. Two bedroom, around 130k.",
            )

            check(
                "initial bedrooms",
                p2["state"].get(
                    "bedrooms"
                ),
                2,
            )

            check(
                "initial budget",
                p2["state"].get(
                    "budget_max"
                ),
                130000,
            )

            check(
                "inventory action",
                p2.get(
                    "executed_action"
                ),
                "SEARCH_INVENTORY",
            )

            # Save business state before social interruption.
            business_before_social = {
                key: p2["state"].get(
                    key
                )
                for key in (
                    "intent",
                    "purpose",
                    "area",
                    "property_type",
                    "bedrooms",
                    "budget_max",
                )
            }

            # 3. Social interruption.
            p3 = post_message(
                client,
                root,
                session_id,
                headers,
                "I'm not feeling well today.",
            )

            check(
                "social decision",
                p3.get(
                    "next_action"
                ),
                "SOCIAL_REPLY",
            )

            for key, value in (
                business_before_social
                .items()
            ):
                check(
                    f"social preserves {key}",
                    p3["state"].get(
                        key
                    ),
                    value,
                )

            # 4. Explicit resume should restore business loop.
            p4 = post_message(
                client,
                root,
                session_id,
                headers,
                "Okay continue.",
            )

            check(
                "resume control",
                p4.get(
                    "control_turn"
                ),
                "RESUME",
            )

            check(
                "resume effective type",
                p4.get(
                    "effective_turn_type"
                ),
                "business",
            )

            check(
                "resume inventory",
                p4.get(
                    "executed_action"
                ),
                "SEARCH_INVENTORY",
            )

            # 5. Correction changes only bedrooms.
            p5 = post_message(
                client,
                root,
                session_id,
                headers,
                "Actually make it 3 bedrooms.",
            )

            check(
                "correction control",
                p5.get(
                    "control_turn"
                ),
                "CORRECTION",
            )

            check(
                "corrected bedrooms",
                p5["state"].get(
                    "bedrooms"
                ),
                3,
            )

            check(
                "budget preserved after bedroom correction",
                p5["state"].get(
                    "budget_max"
                ),
                130000,
            )

            # 6. Change budget.
            p6 = post_message(
                client,
                root,
                session_id,
                headers,
                "My budget is 150k now.",
            )

            check(
                "updated budget",
                p6["state"].get(
                    "budget_max"
                ),
                150000,
            )

            check(
                "3BR preserved",
                p6["state"].get(
                    "bedrooms"
                ),
                3,
            )

            # 7. Contact capture + lead link.
            p7 = post_message(
                client,
                root,
                session_id,
                headers,
                f"Sure, my number is {TEST_PHONE}.",
            )

            check(
                "contact lead action",
                p7.get(
                    "next_action"
                ),
                "CREATE_OR_LINK_LEAD",
            )

            lead_id = p7.get(
                "linked_lead_id"
            )

            require(
                "linked lead required",
                bool(
                    lead_id
                ),
            )

            # 8. Correction AFTER lead is linked.
            # Critical A6 test: do not CREATE_OR_LINK_LEAD again.
            p8 = post_message(
                client,
                root,
                session_id,
                headers,
                "Actually my budget is 145k now.",
            )

            check(
                "linked lead correction budget",
                p8["state"].get(
                    "budget_max"
                ),
                145000,
            )

            require(
                "must not re-run lead link action on ordinary correction",
                p8.get(
                    "next_action"
                )
                != "CREATE_OR_LINK_LEAD",
            )

            require(
                "linked lead should sync silently",
                (
                    p8.get(
                        "lead_sync"
                    )
                    or {}
                ).get(
                    "synced"
                )
                is True,
            )

            # Confirm CRM lead got latest requirements.
            with tenant_conn(
                tenant
            ) as conn:
                lead = conn.execute(
                    """
                    SELECT
                        id,
                        bedrooms,
                        budget_max,
                        preferred_area,
                        property_type,
                        purpose
                    FROM leads
                    WHERE id=%s
                    """,
                    (
                        lead_id,
                    ),
                ).fetchone()

                count_row = conn.execute(
                    """
                    SELECT COUNT(*)::int AS count
                    FROM leads
                    WHERE regexp_replace(
                            COALESCE(phone,''),
                            '[^0-9]',
                            '',
                            'g'
                          )=
                          regexp_replace(
                            %s,
                            '[^0-9]',
                            '',
                            'g'
                          )
                      AND status='ACTIVE'
                    """,
                    (
                        TEST_PHONE,
                    ),
                ).fetchone()

            require(
                "lead exists after correction",
                lead is not None,
            )

            check(
                "lead bedrooms synced",
                lead[
                    "bedrooms"
                ],
                3,
            )

            check(
                "lead budget synced",
                int(
                    lead[
                        "budget_max"
                    ]
                ),
                145000,
            )

            check(
                "no duplicate active lead",
                count_row[
                    "count"
                ],
                1,
            )

            print("")
            print("PASS")
            print(
                "Phase 2H-A6 Website Brain hardening regression suite is working."
            )

    finally:
        cleanup(
            tenant,
            refs=[
                ref2,
                ref3,
            ],
            lead_id=
                lead_id,
        )

        print(
            "Temporary A6 test data removed."
        )


if __name__ == "__main__":
    main()
