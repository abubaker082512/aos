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
from backend.tenant import property_service


def require(
    label,
    condition,
):
    if not condition:
        raise AssertionError(
            label
        )


def main():
    # Property coordinates are required.
    base = {
        "reference_number":
            "TEST-001",
        "title":
            "Test property",
        "purpose":
            "RENT",
        "property_type":
            "Apartment",
    }

    try:
        property_service.normalize_property(
            base
        )

        raise AssertionError(
            "Missing coordinates should fail."
        )

    except ValueError as exc:
        require(
            "Latitude required",
            "Latitude is required"
            in str(
                exc
            ),
        )

    valid = property_service.normalize_property({
        **base,
        "latitude":
            "25.0800000",
        "longitude":
            "55.1400000",
    })

    require(
        "Latitude normalized",
        str(
            valid[
                "latitude"
            ]
        )
        == "25.0800000",
    )

    # Exact map UI payload.
    payload = website_location.build_ui_payload({
        "property": {
            "id":
                "11111111-1111-1111-1111-111111111111",
            "reference_number":
                "APEX-BRAIN-0001",
            "title":
                "Test",
            "latitude":
                25.08,
            "longitude":
                55.14,
            "embed_url":
                "https://www.openstreetmap.org/export/embed.html",
            "open_url":
                "https://www.openstreetmap.org/",
        }
    })

    require(
        "Map payload",
        payload[
            "kind"
        ]
        == "property_location",
    )

    # Direct reply can never be silent.
    fallback = agent_runtime._conversation_fallback_reply(
        {
            "scope":
                agent_runtime.SCOPE_GENERAL_CONVERSATION,
        },
        {},
    )

    require(
        "Conversation fallback",
        bool(
            fallback
        ),
    )

    print("")
    print("PASS")
    print(
        "A11 client requirements stabilization contract passed."
    )


if __name__ == "__main__":
    main()
