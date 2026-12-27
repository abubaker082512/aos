from __future__ import annotations

import argparse
import json

import httpx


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

        # =====================================================
        # Turn 1
        # =====================================================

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

        state1 = first_data[
            "state"
        ]

        check(
            "intent",
            state1.get("intent"),
            "property_search",
        )

        check(
            "area",
            state1.get("area"),
            "Dubai Marina",
        )

        check(
            "property type",
            state1.get(
                "property_type"
            ),
            "apartment",
        )

        check(
            "turn 1 next action",
            first_data.get(
                "next_action"
            ),
            "ASK_QUESTION",
        )

        check(
            "turn 1 question field",
            first_data.get(
                "question_field"
            ),
            "purpose",
        )

        require(
            "turn 1 should have a customer-facing question",
            bool(
                str(
                    first_data.get(
                        "brain_reply"
                    )
                    or ""
                ).strip()
            ),
        )

        require(
            "turn 1 assistant message should be persisted",
            first_data.get(
                "assistant_message"
            )
            is not None,
        )

        # =====================================================
        # Turn 2
        # =====================================================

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

        state2 = second_data[
            "state"
        ]

        check(
            "purpose",
            state2.get("purpose"),
            "RENT",
        )

        check(
            "bedrooms",
            state2.get("bedrooms"),
            2,
        )

        check(
            "budget max",
            state2.get(
                "budget_max"
            ),
            130000,
        )

        check(
            "turn 2 next action",
            second_data.get(
                "next_action"
            ),
            "SEARCH_INVENTORY",
        )

        check(
            "turn 2 reply remains pending for A4",
            second_data.get(
                "brain_reply"
            ),
            None,
        )

        # =====================================================
        # Reload session to prove assistant question persisted.
        # =====================================================

        loaded = client.get(
            root
            + f"/{session_id}",
            headers=headers,
        )

        loaded.raise_for_status()

        session_data = loaded.json()

        assistant_messages = [
            item
            for item in session_data[
                "messages"
            ]
            if item.get("role")
            == "ASSISTANT"
        ]

        require(
            "persisted session should contain at least one assistant message",
            len(
                assistant_messages
            ) >= 1,
        )

        print("")
        print("PASS")
        print(
            "Phase 2H-A3 decision + one-question flow is working."
        )
        print("")
        print(
            "Next action after qualification:",
            second_data[
                "next_action"
            ],
        )
        print(
            "A4 will execute the deterministic inventory search."
        )


if __name__ == "__main__":
    main()
