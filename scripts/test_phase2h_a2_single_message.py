
from __future__ import annotations

import argparse
import json

import httpx


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--tenant",
        default="apex",
    )

    parser.add_argument(
        "--message",
        required=True,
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
        created = client.post(
            root + "/session",
            json={},
        )

        created.raise_for_status()
        session = created.json()

        response = client.post(
            root
            + f"/{session['id']}/message",
            headers={
                "X-AgentOS-Session-Token":
                    session[
                        "session_token"
                    ]
            },
            json={
                "message":
                    args.message
            },
        )

        response.raise_for_status()

        print(
            json.dumps(
                response.json(),
                indent=2,
                default=str,
            )
        )


if __name__ == "__main__":
    main()
