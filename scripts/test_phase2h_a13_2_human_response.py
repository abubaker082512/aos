from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx


PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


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
        created = client.post(root + "/session", json={})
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
                raise AssertionError(data["brain_error"])

            reply = str(data.get("brain_reply") or "")
            require("Brain reply required", bool(reply))

            low = reply.lower()
            require(
                "reasoning leak detected",
                "we are given:" not in low
                and "possible response:" not in low
                and "qualification:" not in low,
            )

            return data

        hello = send("hi")
        require(
            "greeting should be general conversation",
            hello.get("scope") == "GENERAL_CONVERSATION",
        )

        social = send("how are you")
        require(
            "social should be general conversation",
            social.get("scope") == "GENERAL_CONVERSATION",
        )
        require(
            "social should not call business tool",
            social.get("executed_action") in {None, "NONE"},
        )

        first = send(
            "I'm looking for an apartment in Marina."
        )
        require(
            "business scope expected",
            first.get("scope") == "BUSINESS",
        )

        result = send(
            "Rent. Two bedroom, around 130k."
        )
        require(
            "search expected",
            result.get("executed_action")
            == "SEARCH_PROPERTIES",
        )

        chinese = send("我可以看看照片吗？")
        require(
            "Chinese media expected",
            chinese.get("executed_action")
            == "GET_PROPERTY_MEDIA",
        )

        after = send("how are you?")
        require(
            "social after media should stay social",
            after.get("scope") == "GENERAL_CONVERSATION",
        )
        require(
            "social after media should not call tool",
            after.get("executed_action") in {None, "NONE"},
        )

        french = send(
            "Oui, je veux voir les médias."
        )
        require(
            "French media expected",
            french.get("executed_action")
            == "GET_PROPERTY_MEDIA",
        )

    print("")
    print("PASS")
    print(
        "Phase 2H-A13.2 human response/performance checks passed."
    )


if __name__ == "__main__":
    main()
