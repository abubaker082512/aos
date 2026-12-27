from __future__ import annotations

import argparse
import json

import httpx


def assert_equal(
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

    root = (
        args.base_url.rstrip("/")
        + f"/t/{args.tenant}/api/website-brain"
    )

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
        token = session["session_token"]

        headers = {
            "X-AgentOS-Session-Token":
                token
        }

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
        first_data = first.json()

        print("")
        print("MESSAGE 1")
        print(
            json.dumps(
                first_data,
                indent=2,
                default=str,
            )
        )

        state1 = first_data["state"]

        assert_equal(
            "intent",
            state1.get("intent"),
            "property_search",
        )

        assert_equal(
            "area",
            state1.get("area"),
            "Dubai Marina",
        )

        assert_equal(
            "property_type",
            state1.get("property_type"),
            "apartment",
        )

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
        print("MESSAGE 2")
        print(
            json.dumps(
                second_data,
                indent=2,
                default=str,
            )
        )

        state2 = second_data["state"]

        # Previous facts must remain.
        assert_equal(
            "intent preserved",
            state2.get("intent"),
            "property_search",
        )

        assert_equal(
            "area preserved",
            state2.get("area"),
            "Dubai Marina",
        )

        assert_equal(
            "property type preserved",
            state2.get("property_type"),
            "apartment",
        )

        # New facts must be added.
        assert_equal(
            "purpose",
            state2.get("purpose"),
            "RENT",
        )

        assert_equal(
            "bedrooms",
            state2.get("bedrooms"),
            2,
        )

        assert_equal(
            "budget max",
            state2.get("budget_max"),
            130000,
        )

        print("")
        print("PASS")
        print(
            "Phase 2H-A2 memory accumulation is working."
        )


if __name__ == "__main__":
    main()
