
from __future__ import annotations

import argparse
import json
import sys

import httpx


def fail(message: str):
    print("")
    print("FAILED:")
    print(message)
    sys.exit(1)


def assert_equal(
    state: dict,
    key: str,
    expected,
):
    actual = state.get(key)

    if actual != expected:
        fail(
            f"{key}: expected {expected!r}, got {actual!r}"
        )


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Regression test Phase 2H-A2 Website Brain memory."
        )
    )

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
        timeout=240.0
    ) as client:
        create = client.post(
            root + "/session",
            json={},
        )

        create.raise_for_status()

        session = create.json()

        session_id = session["id"]
        token = session["session_token"]

        headers = {
            "X-AgentOS-Session-Token":
                token
        }

        print("")
        print("MESSAGE 1")

        response1 = client.post(
            root
            + f"/{session_id}/message",
            headers=headers,
            json={
                "message":
                    "I'm looking for an apartment in Marina."
            },
        )

        response1.raise_for_status()
        result1 = response1.json()

        print(
            json.dumps(
                result1,
                indent=2,
                default=str,
            )
        )

        if (
            result1.get(
                "processing_status"
            )
            != "STORED_AND_STATE_UPDATED"
        ):
            fail(
                result1.get(
                    "understanding_error"
                )
                or
                "Message 1 understanding did not complete."
            )

        state1 = (
            result1.get(
                "state"
            )
            or {}
        )

        assert_equal(
            state1,
            "intent",
            "property_search",
        )

        assert_equal(
            state1,
            "area",
            "Dubai Marina",
        )

        assert_equal(
            state1,
            "property_type",
            "apartment",
        )

        print("")
        print("MESSAGE 2")

        response2 = client.post(
            root
            + f"/{session_id}/message",
            headers=headers,
            json={
                "message":
                    "Rent. Two bedroom, around 130k."
            },
        )

        response2.raise_for_status()
        result2 = response2.json()

        print(
            json.dumps(
                result2,
                indent=2,
                default=str,
            )
        )

        if (
            result2.get(
                "processing_status"
            )
            != "STORED_AND_STATE_UPDATED"
        ):
            fail(
                result2.get(
                    "understanding_error"
                )
                or
                "Message 2 understanding did not complete."
            )

        state2 = (
            result2.get(
                "state"
            )
            or {}
        )

        # Previous memory must survive.
        assert_equal(
            state2,
            "intent",
            "property_search",
        )

        assert_equal(
            state2,
            "area",
            "Dubai Marina",
        )

        assert_equal(
            state2,
            "property_type",
            "apartment",
        )

        # New information must be added.
        assert_equal(
            state2,
            "purpose",
            "RENT",
        )

        assert_equal(
            state2,
            "bedrooms",
            2,
        )

        assert_equal(
            state2,
            "budget_max",
            130000,
        )

        final = client.get(
            root
            + f"/{session_id}",
            headers=headers,
        )

        final.raise_for_status()
        final_session = final.json()

        print("")
        print("FINAL PERSISTED STATE")
        print(
            json.dumps(
                final_session[
                    "state"
                ],
                indent=2,
                default=str,
            )
        )

        if (
            final_session[
                "state"
            ]
            != state2
        ):
            fail(
                "Reloaded state does not match state returned by message API."
            )

    print("")
    print("PASS")
    print(
        "Phase 2H-A2 memory accumulation works for the client example."
    )


if __name__ == "__main__":
    main()
