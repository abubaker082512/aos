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


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def main():
    context = [
        {
            "id":
                "11111111-1111-1111-1111-111111111111",

            "title":
                "Modern apartment",
        }
    ]

    rescued = agent_runtime._tool_safety_rescue(
        customer_message=
            "can i see location",
        state={
            "_system": {
                "last_shown_property_ids": [
                    "11111111-1111-1111-1111-111111111111"
                ]
            }
        },
        property_context=
            context,
    )

    require(
        "Explicit location request must rescue",
        rescued is not None
        and rescued["action"]["name"]
        == "GET_PROPERTY_LOCATION",
    )

    payload = website_location.build_ui_payload({
        "properties": [
            {
                "id":
                    "11111111-1111-1111-1111-111111111111",

                "reference_number":
                    "P-001",

                "title":
                    "Modern apartment",

                "latitude":
                    25.0800,

                "longitude":
                    55.1400,

                "embed_url":
                    "https://www.openstreetmap.org/export/embed.html",

                "open_url":
                    "https://www.openstreetmap.org/",
            }
        ]
    })

    require(
        "Map payload must render",
        payload is not None
        and payload["kind"]
        == "property_location"
        and payload["count"]
        == 1,
    )

    print("")
    print("PASS")
    print(
        "A11 final location display regression passed."
    )


if __name__ == "__main__":
    main()
