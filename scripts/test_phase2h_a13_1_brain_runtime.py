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

    with httpx.Client(timeout=240.0) as client:
        created = client.post(
            root + "/session",
            json={},
        )
        created.raise_for_status()

        session = created.json()
        sid = session["id"]

        headers = {
            "X-AgentOS-Session-Token":
                session["session_token"]
        }

        def send(message: str):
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
                raise AssertionError(data["brain_error"])

            require(
                "Brain reply required",
                bool(data.get("brain_reply")),
            )

            return data

        send("hi")

        social = send("how are you")
        require(
            "social turn must not execute property action",
            social.get("executed_action") in {None, "NONE"},
        )

        send("I'm looking for an apartment in Marina.")

        result = send("Rent. Two bedroom, around 130k.")
        require(
            "search expected",
            result.get("executed_action")
            == "SEARCH_PROPERTIES",
        )

        chinese = send("我可以看看照片吗？")
        require(
            "Chinese media request must use media",
            chinese.get("executed_action")
            == "GET_PROPERTY_MEDIA",
        )
        require(
            "media payload required",
            (chinese.get("ui_payload") or {}).get("kind")
            == "property_media",
        )

        social_after = send("how are you?")
        require(
            "social after media must stay social",
            social_after.get("executed_action")
            in {None, "NONE"},
        )

        french = send("Oui, je veux voir les médias.")
        require(
            "French media request must use media",
            french.get("executed_action")
            == "GET_PROPERTY_MEDIA",
        )

    print("")
    print("PASS")
    print(
        "Phase 2H-A13.1 Brain-runtime Website integration checks passed."
    )


if __name__ == "__main__":
    main()
