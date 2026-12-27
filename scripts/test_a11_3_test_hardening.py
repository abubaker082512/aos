from __future__ import annotations

import os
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


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def base_plan():
    return {
        "scope": "BUSINESS",
        "intent": "property_followup",
        "response_language": "English",
        "memory_set": {},
        "memory_clear": [],
        "qualification": {},
        "action_name": "NONE",
        "action_arguments": {
            "property_id": None,
            "reference_number": None,
            "property_index": None,
            "selection": None,
            "selection_direction": None,
            "media_type": None,
            "location": None,
        },
        "reply": "",
        "reason": "",
    }


def main():
    os.environ[
        "AGENTOS_FAST_LOCAL_TEST"
    ] = "true"

    properties = [
        {
            "id": "p1",
            "reference_number": "TEST-1",
            "title": "Option One",
            "price": 135000,
            "currency": "AED",
            "bedrooms": 2,
            "bathrooms": 3,
            "size": 1100,
            "size_unit": "sqft",
        },
        {
            "id": "p2",
            "reference_number": "TEST-2",
            "title": "Option Two",
            "price": 125000,
            "currency": "AED",
            "bedrooms": 2,
            "bathrooms": 2,
            "size": 950,
            "size_unit": "sqft",
        },
        {
            "id": "p3",
            "reference_number": "TEST-3",
            "title": "Option Three",
            "price": 145000,
            "currency": "AED",
            "bedrooms": 3,
            "bathrooms": 4,
            "size": 1400,
            "size_unit": "sqft",
        },
    ]

    # Explicit second property.
    second = agent_runtime._deterministic_grounded_followup(
        plan=base_plan(),
        customer_message=
            "show me the second property",
        property_context=
            properties,
        current_state={},
    )

    require(
        "second property",
        second[
            "action_arguments"
        ][
            "property_index"
        ]
        == 2,
    )

    require(
        "second details",
        second[
            "action_name"
        ]
        == "GET_PROPERTY_DETAILS",
    )

    # Media of third.
    media = agent_runtime._deterministic_grounded_followup(
        plan=base_plan(),
        customer_message=
            "show media of the third one",
        property_context=
            properties,
        current_state={},
    )

    require(
        "third media index",
        media[
            "action_arguments"
        ][
            "property_index"
        ]
        == 3,
    )

    require(
        "third media action",
        media[
            "action_name"
        ]
        == "GET_PROPERTY_MEDIA",
    )

    # Location of first.
    location = agent_runtime._deterministic_grounded_followup(
        plan=base_plan(),
        customer_message=
            "where is the first one?",
        property_context=
            properties,
        current_state={},
    )

    require(
        "first location index",
        location[
            "action_arguments"
        ][
            "property_index"
        ]
        == 1,
    )

    require(
        "first location action",
        location[
            "action_name"
        ]
        == "GET_PROPERTY_LOCATION",
    )

    # Cheapest grounded selection.
    cheapest = agent_runtime._deterministic_grounded_followup(
        plan=base_plan(),
        customer_message=
            "show media of the cheapest one",
        property_context=
            properties,
        current_state={},
    )

    require(
        "cheapest index",
        cheapest[
            "action_arguments"
        ][
            "property_index"
        ]
        == 2,
    )

    # Set comparison.
    comparison = agent_runtime._deterministic_grounded_followup(
        plan=base_plan(),
        customer_message=
            "compare them",
        property_context=
            properties,
        current_state={},
    )

    require(
        "compare all",
        comparison[
            "action_arguments"
        ][
            "selection"
        ]
        == "ALL",
    )

    # Fast grounded answer.
    answer = agent_runtime._grounded_multi_property_answer(
        "which one is cheaper?",
        properties,
    )

    require(
        "cheapest answer grounded",
        "Option Two"
        in answer
        and "125,000 AED"
        in answer,
    )

    # Search list must expose stable numbers.
    search_reply = agent_runtime._grounded_search_reply({
        "properties":
            properties,
    })

    require(
        "numbered search results",
        "1. Option One"
        in search_reply
        and "2. Option Two"
        in search_reply
        and "3. Option Three"
        in search_reply,
    )

    print("")
    print("PASS")
    print(
        "A11.3 test-hardening contract passed."
    )


if __name__ == "__main__":
    main()
