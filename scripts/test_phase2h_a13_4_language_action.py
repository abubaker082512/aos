from __future__ import annotations

import argparse
import re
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


def require(
    label,
    condition,
):
    if not condition:
        raise AssertionError(
            label
        )


def has_han(
    text: str,
) -> bool:
    return bool(
        re.search(
            r"[\u3400-\u4DBF\u4E00-\u9FFF]",
            str(
                text
                or ""
            ),
        )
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

        sid = session[
            "id"
        ]

        headers = {
            "X-AgentOS-Session-Token":
                session[
                    "session_token"
                ]
        }

        def send(
            message: str,
        ):
            response = client.post(
                root
                + f"/{sid}/message",
                headers=headers,
                json={
                    "message":
                        message
                },
            )

            response.raise_for_status()

            data = response.json()

            print("")
            print(
                "CUSTOMER:",
                message,
            )

            print(
                "BRAIN:",
                data.get(
                    "brain_reply"
                ),
            )

            print(
                "scope:",
                data.get(
                    "scope"
                ),
                "| intent:",
                data.get(
                    "intent"
                ),
                "| action:",
                data.get(
                    "executed_action"
                ),
                "| language:",
                data.get(
                    "response_language"
                ),
            )

            if data.get(
                "brain_error"
            ):
                raise AssertionError(
                    data[
                        "brain_error"
                    ]
                )

            require(
                "Brain reply required",
                bool(
                    data.get(
                        "brain_reply"
                    )
                ),
            )

            return data

        hello = send(
            "hi"
        )

        require(
            "English greeting must not switch to Chinese",
            not has_han(
                hello.get(
                    "brain_reply"
                )
                or ""
            ),
        )

        social = send(
            "how are you"
        )

        require(
            "social must not execute business action",
            social.get(
                "executed_action"
            )
            in {
                None,
                "NONE",
            },
        )

        first = send(
            "i want apartment for rent"
        )

        require(
            "location should still be needed",
            first.get(
                "executed_action"
            )
            in {
                None,
                "NONE",
            },
        )

        second = send(
            "yes search apartment with 3 bedrooms"
        )

        require(
            "location is still missing so no search yet",
            second.get(
                "executed_action"
            )
            in {
                None,
                "NONE",
            },
        )

        final = send(
            "yes search in dubai marina"
        )

        require(
            "completed criteria must execute real inventory search",
            final.get(
                "executed_action"
            )
            == "SEARCH_PROPERTIES",
        )

        reply = str(
            final.get(
                "brain_reply"
            )
            or ""
        ).lower()

        require(
            "search result must not tell customer to wait",
            "please wait"
            not in reply,
        )

        require(
            "search result must not pretend search is pending",
            not (
                "searching"
                in reply
                and "..."
                in reply
            ),
        )

    print("")
    print("PASS")
    print(
        "Phase 2H-A13.4 language/action maturity checks passed."
    )


if __name__ == "__main__":
    main()
