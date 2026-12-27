from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.tenant import service as tenant_service
from backend.tenant.service import tenant_conn


def check(label, actual, expected):
    if actual != expected:
        raise AssertionError(
            f"{label}: expected {expected!r}, got {actual!r}"
        )


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def create_test_property(tenant):
    ref = "A7-CLIENT-" + uuid.uuid4().hex[:8].upper()

    with tenant_conn(tenant) as conn:
        conn.execute(
            """
            INSERT INTO properties(
                reference_number,title,description,purpose,
                property_type,area,community,building,
                bedrooms,bathrooms,price,currency,size,
                size_unit,furnishing,status,source,
                created_at,updated_at
            )
            VALUES(
                %s,
                'Client Compliance 2 Bedroom Apartment',
                'Temporary A7 client compliance property.',
                'RENT','apartment','Dubai Marina',
                'Dubai Marina','Client Test Tower',
                2,2,125000,'AED',1200,'sqft',
                'FURNISHED','ACTIVE','SYSTEM_TEST',
                NOW(),NOW()
            )
            """,
            (ref,),
        )

    return ref


def send(client, root, sid, headers, message):
    r = client.post(
        root + f"/{sid}/message",
        headers=headers,
        json={"message": message},
    )
    r.raise_for_status()
    data = r.json()

    print("")
    print("CUSTOMER:", message)
    print(json.dumps(data, indent=2, default=str))
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", default="apex")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )
    args = parser.parse_args()

    tenant = tenant_service.ensure_workspace_ready(
        tenant_service.get_tenant_by_slug(args.tenant)
    )

    ref = create_test_property(tenant)

    root = (
        args.base_url.rstrip("/")
        + f"/t/{args.tenant}/api/website-brain"
    )

    try:
        with httpx.Client(timeout=180.0) as client:
            created = client.post(root + "/session", json={})
            created.raise_for_status()
            s = created.json()

            headers = {
                "X-AgentOS-Session-Token":
                    s["session_token"]
            }

            p1 = send(
                client, root, s["id"], headers,
                "I'm looking for an apartment in Marina."
            )

            check("intent", p1["state"].get("intent"), "property_search")
            check("area", p1["state"].get("area"), "Dubai Marina")
            check("type", p1["state"].get("property_type"), "apartment")
            check("question field", p1.get("question_field"), "purpose")

            p2 = send(
                client, root, s["id"], headers,
                "Rent. Two bedroom, around 130k."
            )

            check("purpose", p2["state"].get("purpose"), "RENT")
            check("bedrooms", p2["state"].get("bedrooms"), 2)
            check("budget", p2["state"].get("budget_max"), 130000)
            check("search", p2.get("executed_action"), "SEARCH_INVENTORY")

            refs = {
                x.get("reference_number")
                for x in (p2.get("tool_result") or {}).get(
                    "properties", []
                )
            }
            require("actual DB listing required", ref in refs)

            check(
                "contact requested after value",
                (p2.get("contact_capture") or {}).get("status"),
                "REQUESTED",
            )

            p3 = send(
                client, root, s["id"], headers,
                "I want to speak with an agent."
            )

            check("handoff action", p3.get("next_action"), "HANDOFF")
            check(
                "handoff outcome",
                p3.get("conversation_outcome"),
                "HANDOFF_REQUESTED",
            )
            require(
                "handoff must not search inventory",
                p3.get("executed_action") is None,
            )

            created2 = client.post(root + "/session", json={})
            created2.raise_for_status()
            s2 = created2.json()

            headers2 = {
                "X-AgentOS-Session-Token":
                    s2["session_token"]
            }

            p4 = send(
                client, root, s2["id"], headers2,
                "That's all."
            )

            check("end action", p4.get("next_action"), "END")
            check(
                "end outcome",
                p4.get("conversation_outcome"),
                "ENDED",
            )

            loaded = client.get(
                root + f"/{s2['id']}",
                headers=headers2,
            )
            loaded.raise_for_status()

            check(
                "persisted end outcome",
                loaded.json().get("outcome_status"),
                "ENDED",
            )

            print("")
            print("PASS")
            print(
                "Website client-requirement compliance flow is complete."
            )

    finally:
        with tenant_conn(tenant) as conn:
            conn.execute(
                "DELETE FROM properties WHERE reference_number=%s",
                (ref,),
            )

        print("Temporary A7 compliance property removed.")


if __name__ == "__main__":
    main()
