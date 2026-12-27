from __future__ import annotations

import argparse
import sys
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


def require(label, condition):
    if not condition:
        raise AssertionError(label)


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

    with httpx.Client(
        timeout=httpx.Timeout(
            420.0,
            connect=10.0,
            read=420.0,
            write=30.0,
            pool=30.0,
        )
    ) as client:
        created = client.post(
            root + "/session",
            json={},
        )
        created.raise_for_status()
        session = created.json()

        headers = {
            "X-AgentOS-Session-Token":
                session["session_token"]
        }

        sid = session["id"]

        def send(message):
            response = client.post(
                root + f"/{sid}/message",
                headers=headers,
                json={"message": message},
            )
            response.raise_for_status()
            data = response.json()

            print("")
            print("CUSTOMER:", message)
            print("BRAIN:", data.get("brain_reply"))
            print(
                "scope:",
                data.get("scope"),
                "| intent:",
                data.get("intent"),
                "| action:",
                data.get("executed_action"),
                "| language:",
                data.get("response_language"),
            )

            if data.get("brain_error"):
                raise AssertionError(
                    data["brain_error"]
                )

            require(
                "Brain reply required",
                bool(
                    data.get("brain_reply")
                ),
            )

            return data

        hello = send("hi")
        require(
            "greeting must be general conversation",
            hello.get("scope")
            == "GENERAL_CONVERSATION",
        )

        social = send("how are you")
        require(
            "small talk must stay general conversation",
            social.get("scope")
            == "GENERAL_CONVERSATION",
        )

        first = send(
            "i want apartment for rent"
        )

        require(
            "rental request must be business",
            first.get("scope")
            == "BUSINESS",
        )

        require(
            "business intent should not remain greeting",
            str(
                first.get("intent")
                or ""
            ).lower()
            not in {
                "greeting",
                "welcome",
            },
        )

        second = send(
            "yes search apartment with 3 bedrooms"
        )

        require(
            "bedroom turn must remain business",
            second.get("scope")
            == "BUSINESS",
        )

        final = send(
            "yes search in dubai marina"
        )

        require(
            "complete search must execute real inventory tool",
            final.get("executed_action")
            == "SEARCH_PROPERTIES",
        )

        lower_reply = str(
            final.get("brain_reply")
            or ""
        ).lower()

        require(
            "completed search must not tell customer to wait",
            "please wait"
            not in lower_reply,
        )

    print("")
    print("PASS")
    print(
        "Phase 2H-A16 live semantic coherence checks passed."
    )


if __name__ == "__main__":
    main()
