from __future__ import annotations

import argparse
import json

import httpx


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Smoke test Phase 2H-A1 Website Brain session APIs."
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
        timeout=30.0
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

        for text in [
            "I'm looking for an apartment in Marina.",
            "Rent. Two bedroom, around 130k.",
        ]:
            response = client.post(
                root
                + f"/{session_id}/message",
                headers=headers,
                json={
                    "message":
                        text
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

        loaded = client.get(
            root
            + f"/{session_id}",
            headers=headers,
        )

        loaded.raise_for_status()

        print("")
        print("FINAL SESSION")
        print(
            json.dumps(
                loaded.json(),
                indent=2,
                default=str,
            )
        )


if __name__ == "__main__":
    main()
