from __future__ import annotations

import argparse
import json

import httpx


def check(label, actual, expected):
    if actual != expected:
        raise AssertionError(
            f"{label}: expected {expected!r}, got {actual!r}"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", default="apex")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )
    args = parser.parse_args()

    root = (
        args.base_url.rstrip("/")
        + f"/t/{args.tenant}/api/website-brain"
    )

    with httpx.Client(timeout=180.0) as client:
        created = client.post(
            root + "/session",
            json={},
        )
        created.raise_for_status()

        session = created.json()

        session_id = session["id"]
        token = session["session_token"]

        headers = {
            "X-AgentOS-Session-Token": token
        }

        messages = [
            "I'm looking for an apartment in Marina.",
            "Rent. Two bedroom, around 130k.",
        ]

        states = []

        for index, message in enumerate(messages, 1):
            response = client.post(
                root + f"/{session_id}/message",
                headers=headers,
                json={"message": message},
            )
            response.raise_for_status()

            payload = response.json()

            print("")
            print(f"MESSAGE {index}")
            print(
                json.dumps(
                    payload,
                    indent=2,
                    default=str,
                )
            )

            states.append(payload["state"])

        first = states[0]

        check(
            "intent",
            first.get("intent"),
            "property_search",
        )

        check(
            "area",
            first.get("area"),
            "Dubai Marina",
        )

        check(
            "property_type",
            first.get("property_type"),
            "apartment",
        )

        second = states[1]

        check(
            "intent preserved",
            second.get("intent"),
            "property_search",
        )

        check(
            "area preserved",
            second.get("area"),
            "Dubai Marina",
        )

        check(
            "property type preserved",
            second.get("property_type"),
            "apartment",
        )

        check(
            "purpose",
            second.get("purpose"),
            "RENT",
        )

        check(
            "bedrooms",
            second.get("bedrooms"),
            2,
        )

        check(
            "budget max",
            second.get("budget_max"),
            130000,
        )

        print("")
        print("PASS")
        print(
            "Phase 2H-A2 hybrid memory extraction is working."
        )


if __name__ == "__main__":
    main()
