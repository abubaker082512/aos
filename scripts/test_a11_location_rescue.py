from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(
        0,
        str(PROJECT_ROOT),
    )


from backend.brain import agent_runtime
from backend.brain.channels import website_location


class FakeProvider:
    provider_name = "ollama"
    model_name = "qwen3:4b"

    def __init__(self):
        self.calls = 0

    def generate(
        self,
        prompt,
        *,
        structured=False,
        max_tokens=0,
        temperature=0,
    ):
        self.calls += 1

        # Fail the full structured planner.
        if self.calls == 1:
            return "not json"

        # Fail compact structured repair.
        if self.calls == 2:
            return "still not json"

        # Fail plain JSON repair.
        if self.calls == 3:
            return "no object here"

        # Final semantic rescue succeeds.
        return "LOCATION"


class Context:
    def __init__(self):
        self.provider = FakeProvider()


def require(
    label,
    condition,
):
    if not condition:
        raise AssertionError(
            label
        )


def main():
    context = Context()

    payload = agent_runtime._generate_plan_with_recovery(
        context=context,
        full_prompt="full",
        recovery_prompt="repair",
        state={
            "area":
                "JBR",
        },
        customer_message=
            "can i see location",
        property_context=[
            {
                "id":
                    "11111111-1111-1111-1111-111111111111",
                "title":
                    "First",
            },
            {
                "id":
                    "22222222-2222-2222-2222-222222222222",
                "title":
                    "Second",
            },
        ],
    )

    require(
        "semantic rescue should choose location",
        payload[
            "action"
        ][
            "name"
        ]
        == "GET_PROPERTY_LOCATION",
    )

    multi = {
        "properties": [
            {
                "id":
                    "11111111-1111-1111-1111-111111111111",
                "title":
                    "First",
                "latitude":
                    25.08,
                "longitude":
                    55.14,
                "embed_url":
                    "https://www.openstreetmap.org/export/embed.html?1",
                "open_url":
                    "https://www.openstreetmap.org/?1",
            },
            {
                "id":
                    "22222222-2222-2222-2222-222222222222",
                "title":
                    "Second",
                "latitude":
                    25.081,
                "longitude":
                    55.141,
                "embed_url":
                    "https://www.openstreetmap.org/export/embed.html?2",
                "open_url":
                    "https://www.openstreetmap.org/?2",
            },
        ]
    }

    ui = website_location.build_ui_payload(
        multi
    )

    require(
        "two map cards",
        ui[
            "count"
        ]
        == 2,
    )

    print("")
    print("PASS")
    print(
        "A11 location rescue regression passed."
    )


if __name__ == "__main__":
    main()
