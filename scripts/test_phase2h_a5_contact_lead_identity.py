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


TEST_PHONE = "+971 50 555 1234"
TEST_PHONE_DIGITS = "971505551234"


def check(label, actual, expected):
    if actual != expected:
        raise AssertionError(
            f"{label}: expected {expected!r}, got {actual!r}"
        )


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def create_test_property(
    tenant,
) -> str:
    ref = (
        "A5-TEST-"
        + uuid.uuid4().hex[:10].upper()
    )

    with tenant_conn(tenant) as conn:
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
                'A5 Regression Test 2 Bedroom Apartment',
                'Temporary AgentOS A5 regression property.',
                'RENT',
                'apartment',
                'Dubai Marina',
                'Dubai Marina',
                'A5 Test Tower',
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
            """,
            (ref,),
        )

    return ref


def cleanup(
    tenant,
    *,
    property_ref: str,
    lead_id: str | None,
):
    with tenant_conn(tenant) as conn:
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
                  AND notes='Created from AgentOS inbound Website Chat.'
                """,
                (lead_id,),
            )

        conn.execute(
            """
            DELETE FROM properties
            WHERE reference_number=%s
            """,
            (property_ref,),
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

    property_ref = (
        create_test_property(
            tenant
        )
    )

    lead_id = None

    root = (
        args.base_url.rstrip("/")
        + f"/t/{args.tenant}/api/website-brain"
    )

    print(
        "Temporary property:",
        property_ref,
    )

    try:
        with httpx.Client(
            timeout=180.0
        ) as client:

            session_resp = client.post(
                root + "/session",
                json={},
            )

            session_resp.raise_for_status()
            session = session_resp.json()

            session_id = session["id"]
            token = session["session_token"]

            headers = {
                "X-AgentOS-Session-Token":
                    token
            }

            # ---------------------------------------------
            # Turn 1
            # ---------------------------------------------
            first = client.post(
                root
                + f"/{session_id}/message",
                headers=headers,
                json={
                    "message":
                        "I'm looking for an apartment in Marina."
                },
            )

            first.raise_for_status()

            check(
                "turn 1 next action",
                first.json().get(
                    "next_action"
                ),
                "ASK_QUESTION",
            )

            # ---------------------------------------------
            # Turn 2 - inventory value + contact request.
            # ---------------------------------------------
            second = client.post(
                root
                + f"/{session_id}/message",
                headers=headers,
                json={
                    "message":
                        "Rent. Two bedroom, around 130k."
                },
            )

            second.raise_for_status()
            second_data = second.json()

            print("")
            print("VALUE + CONTACT REQUEST")
            print(
                json.dumps(
                    second_data,
                    indent=2,
                    default=str,
                )
            )

            check(
                "inventory action",
                second_data.get(
                    "executed_action"
                ),
                "SEARCH_INVENTORY",
            )

            capture = (
                second_data.get(
                    "contact_capture"
                )
                or {}
            )

            check(
                "contact requested",
                capture.get(
                    "status"
                ),
                "REQUESTED",
            )

            require(
                "reply must ask for phone after value",
                "phone"
                in str(
                    second_data.get(
                        "brain_reply"
                    )
                    or ""
                ).lower(),
            )

            # ---------------------------------------------
            # Turn 3 - customer provides contact.
            # Must create/link lead rather than repeat
            # inventory search.
            # ---------------------------------------------
            third = client.post(
                root
                + f"/{session_id}/message",
                headers=headers,
                json={
                    "message":
                        f"Sure, my number is {TEST_PHONE}."
                },
            )

            third.raise_for_status()
            third_data = third.json()

            print("")
            print("CONTACT CAPTURED")
            print(
                json.dumps(
                    third_data,
                    indent=2,
                    default=str,
                )
            )

            check(
                "lead action",
                third_data.get(
                    "next_action"
                ),
                "CREATE_OR_LINK_LEAD",
            )

            lead_id = (
                third_data.get(
                    "linked_lead_id"
                )
            )

            require(
                "lead id is required",
                bool(lead_id),
            )

            require(
                "contact turn must not execute inventory again",
                third_data.get(
                    "executed_action"
                )
                is None,
            )

            # ---------------------------------------------
            # Verify CRM lead fields.
            # ---------------------------------------------
            with tenant_conn(
                tenant
            ) as conn:
                lead = conn.execute(
                    """
                    SELECT *
                    FROM leads
                    WHERE id=%s
                    """,
                    (lead_id,),
                ).fetchone()

                identity = conn.execute(
                    """
                    SELECT *
                    FROM customer_identity_links
                    WHERE lead_id=%s
                      AND identity_type='PHONE'
                    """,
                    (lead_id,),
                ).fetchone()

            require(
                "CRM lead must exist",
                lead is not None,
            )

            check(
                "lead purpose",
                lead["purpose"],
                "RENT",
            )

            check(
                "lead area",
                lead["preferred_area"],
                "Dubai Marina",
            )

            check(
                "lead property type",
                lead["property_type"],
                "apartment",
            )

            check(
                "lead bedrooms",
                lead["bedrooms"],
                2,
            )

            check(
                "lead budget max",
                int(
                    lead["budget_max"]
                ),
                130000,
            )

            check(
                "lead source",
                lead["lead_source"],
                "Website Chat",
            )

            require(
                "identity bridge must exist",
                identity is not None,
            )

            check(
                "normalized phone",
                identity[
                    "normalized_value"
                ],
                TEST_PHONE_DIGITS,
            )

            # ---------------------------------------------
            # Second Website session with same phone must
            # link same lead instead of duplicating.
            # ---------------------------------------------
            second_session_resp = (
                client.post(
                    root + "/session",
                    json={},
                )
            )

            second_session_resp.raise_for_status()

            session2 = (
                second_session_resp.json()
            )

            headers2 = {
                "X-AgentOS-Session-Token":
                    session2[
                        "session_token"
                    ]
            }

            same_customer = client.post(
                root
                + f"/{session2['id']}/message",
                headers=headers2,
                json={
                    "message": (
                        "I'm looking for an apartment in Marina "
                        f"and my number is {TEST_PHONE}."
                    )
                },
            )

            same_customer.raise_for_status()

            same_data = (
                same_customer.json()
            )

            print("")
            print("IDENTITY RE-LINK TEST")
            print(
                json.dumps(
                    same_data,
                    indent=2,
                    default=str,
                )
            )

            check(
                "same lead linked",
                same_data.get(
                    "linked_lead_id"
                ),
                lead_id,
            )

            capture2 = (
                same_data.get(
                    "contact_capture"
                )
                or {}
            )

            check(
                "existing lead should not be duplicated",
                capture2.get(
                    "lead_created"
                ),
                False,
            )

            print("")
            print("PASS")
            print(
                "Phase 2H-A5 contact capture + create/link lead "
                "+ identity bridge is working."
            )

    finally:
        cleanup(
            tenant,
            property_ref=property_ref,
            lead_id=lead_id,
        )

        print(
            "Temporary A5 test data removed."
        )


if __name__ == "__main__":
    main()
