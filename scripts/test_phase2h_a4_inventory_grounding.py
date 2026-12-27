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


def check(
    label,
    actual,
    expected,
):
    if actual != expected:
        raise AssertionError(
            f"{label}: expected {expected!r}, got {actual!r}"
        )


def require(
    label,
    condition,
):
    if not condition:
        raise AssertionError(
            label
        )


def create_test_property(
    tenant,
) -> str:
    ref = (
        "A4-TEST-"
        + uuid.uuid4().hex[
            :10
        ].upper()
    )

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
                'A4 Regression Test 2 Bedroom Apartment',
                'Temporary AgentOS A4 regression property.',
                'RENT',
                'apartment',
                'Dubai Marina',
                'Dubai Marina',
                'A4 Test Tower',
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
            (
                ref,
            ),
        )

    return ref


def delete_test_property(
    tenant,
    ref: str,
):
    with tenant_conn(
        tenant
    ) as conn:
        conn.execute(
            """
            DELETE FROM properties
            WHERE reference_number=%s
            """,
            (
                ref,
            ),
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
        .get_tenant_by_slug(
            args.tenant
        )
    )

    tenant = (
        tenant_service
        .ensure_workspace_ready(
            tenant
        )
    )

    ref = create_test_property(
        tenant
    )

    print(
        "Temporary property:",
        ref,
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
                root
                + "/session",
                json={},
            )

            created.raise_for_status()

            session = (
                created.json()
            )

            session_id = (
                session["id"]
            )

            token = (
                session[
                    "session_token"
                ]
            )

            headers = {
                "X-AgentOS-Session-Token":
                    token
            }

            # Turn 1: qualification question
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

            first_data = (
                first.json()
            )

            print("")
            print("MESSAGE 1")
            print(
                json.dumps(
                    first_data,
                    indent=2,
                    default=str,
                )
            )

            check(
                "turn 1 action",
                first_data.get(
                    "next_action"
                ),
                "ASK_QUESTION",
            )

            # Turn 2: qualifies enough to search.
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

            second_data = (
                second.json()
            )

            print("")
            print("MESSAGE 2")
            print(
                json.dumps(
                    second_data,
                    indent=2,
                    default=str,
                )
            )

            check(
                "decision",
                second_data.get(
                    "next_action"
                ),
                "SEARCH_INVENTORY",
            )

            check(
                "executed action",
                second_data.get(
                    "executed_action"
                ),
                "SEARCH_INVENTORY",
            )

            tool_result = (
                second_data.get(
                    "tool_result"
                )
                or {}
            )

            check(
                "tool",
                tool_result.get(
                    "tool"
                ),
                "inventory.search",
            )

            require(
                "inventory should return at least one matching property",
                int(
                    tool_result.get(
                        "total_count"
                    )
                    or 0
                ) >= 1,
            )

            refs = {
                item.get(
                    "reference_number"
                )
                for item in (
                    tool_result.get(
                        "properties"
                    )
                    or []
                )
            }

            require(
                "temporary property must be in deterministic search result",
                ref in refs,
            )

            reply = str(
                second_data.get(
                    "brain_reply"
                )
                or ""
            ).strip()

            require(
                "grounded customer reply is required",
                bool(
                    reply
                ),
            )

            require(
                "assistant inventory reply must be persisted",
                second_data.get(
                    "assistant_message"
                )
                is not None,
            )

            print("")
            print("PASS")
            print(
                "Phase 2H-A4 tenant inventory search + grounded reply is working."
            )

            print("")
            print(
                "Matched reference:",
                ref,
            )

    finally:
        delete_test_property(
            tenant,
            ref,
        )

        print(
            "Temporary property removed."
        )


if __name__ == "__main__":
    main()
