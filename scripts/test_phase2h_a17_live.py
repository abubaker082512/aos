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

            require(
                "No brain_error allowed",
                not data.get(
                    "brain_error"
                ),
            )

            require(
                "Every turn must have a reply",
                bool(
                    data.get(
                        "brain_reply"
                    )
                ),
            )

            return data

        hello = send("hi")
        social = send("how are you")

        first = send(
            "i want apartment for rent"
        )

        require(
            "rental request business",
            first.get("scope")
            == "BUSINESS",
        )

        second = send(
            "yes search apartment with 3 bedrooms"
        )

        final = send(
            "yes search in dubai marina"
        )

        require(
            "completed search executes",
            final.get("executed_action")
            == "SEARCH_PROPERTIES",
        )

        require(
            "no pending-search language",
            "please wait"
            not in str(
                final.get(
                    "brain_reply"
                )
                or ""
            ).lower(),
        )

    print("")
    print("PASS")
    print(
        "Phase 2H-A17 live non-failing conversation passed."
    )


if __name__ == "__main__":
    main()
