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


LEAK_MARKERS = [
    "we are given",
    "we must",
    "current remembered customer state",
    "actual tool result",
    "strict grounding rules",
    "the brain has already decided",
    "natural response idea",
]


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def no_leak(label, text):
    value = str(
        text or ""
    ).lower()

    for marker in LEAK_MARKERS:
        if marker in value:
            raise AssertionError(
                f"{label}: internal reasoning leaked: {marker!r}"
            )


def create_test_property(
    tenant,
) -> str:
    ref = (
        "A6FIX-"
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
                'A6 Fix Test Apartment',
                'Temporary test listing.',
                'RENT',
                'apartment',
                'Dubai Marina',
                'Dubai Marina',
                'A6 Fix Tower',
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", default="apex")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )
    args = parser.parse_args()

    tenant = tenant_service.ensure_workspace_ready(
        tenant_service.get_tenant_by_slug(
            args.tenant
        )
    )

    ref = create_test_property(
        tenant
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

            session = created.json()
            session_id = session["id"]

            headers = {
                "X-AgentOS-Session-Token":
                    session["session_token"]
            }

            # 1. Qualification question must be clean.
            first = client.post(
                root + f"/{session_id}/message",
                headers=headers,
                json={
                    "message":
                        "I'm looking for an apartment in Marina."
                },
            )
            first.raise_for_status()
            p1 = first.json()

            print("")
            print("TURN 1")
            print(
                json.dumps(
                    p1,
                    indent=2,
                    default=str,
                )
            )

            require(
                "turn 1 must ask purpose",
                p1.get("question_field")
                == "purpose",
            )

            no_leak(
                "turn 1 reply",
                p1.get("brain_reply"),
            )

            require(
                "turn 1 reply should be reasonably short",
                len(
                    str(
                        p1.get("brain_reply")
                        or ""
                    )
                ) < 500,
            )

            # 2. Grounded inventory reply must be clean.
            second = client.post(
                root + f"/{session_id}/message",
                headers=headers,
                json={
                    "message":
                        "Rent. Two bedroom, around 130k."
                },
            )
            second.raise_for_status()
            p2 = second.json()

            print("")
            print("TURN 2")
            print(
                json.dumps(
                    p2,
                    indent=2,
                    default=str,
                )
            )

            require(
                "turn 2 must search inventory",
                p2.get("executed_action")
                == "SEARCH_INVENTORY",
            )

            no_leak(
                "inventory reply",
                p2.get("brain_reply"),
            )

            require(
                "inventory reply should mention actual test reference "
                "or use a clean deterministic match reply",
                (
                    ref
                    in str(
                        p2.get("brain_reply")
                        or ""
                    )
                    or "matching"
                    in str(
                        p2.get("brain_reply")
                        or ""
                    ).lower()
                ),
            )

            # 3. Social interruption MUST NOT search inventory.
            third = client.post(
                root + f"/{session_id}/message",
                headers=headers,
                json={
                    "message":
                        "I'm not feeling well today."
                },
            )
            third.raise_for_status()
            p3 = third.json()

            print("")
            print("TURN 3")
            print(
                json.dumps(
                    p3,
                    indent=2,
                    default=str,
                )
            )

            require(
                "social turn must be SOCIAL_REPLY",
                p3.get("next_action")
                == "SOCIAL_REPLY",
            )

            require(
                "social turn must not execute inventory",
                p3.get("executed_action")
                is None,
            )

            require(
                "effective turn must be social",
                p3.get("effective_turn_type")
                == "social",
            )

            no_leak(
                "social reply",
                p3.get("brain_reply"),
            )

            # 4. Resume should restore business flow.
            fourth = client.post(
                root + f"/{session_id}/message",
                headers=headers,
                json={
                    "message":
                        "Okay continue."
                },
            )
            fourth.raise_for_status()
            p4 = fourth.json()

            print("")
            print("TURN 4")
            print(
                json.dumps(
                    p4,
                    indent=2,
                    default=str,
                )
            )

            require(
                "resume control expected",
                p4.get("control_turn")
                == "RESUME",
            )

            require(
                "resume should be business",
                p4.get("effective_turn_type")
                == "business",
            )

            print("")
            print("PASS")
            print(
                "A6 reasoning-leak + social-interruption hotfix is working."
            )

    finally:
        with tenant_conn(tenant) as conn:
            conn.execute(
                """
                DELETE FROM properties
                WHERE reference_number=%s
                """,
                (ref,),
            )

        print(
            "Temporary A6 fix test property removed."
        )


if __name__ == "__main__":
    main()
