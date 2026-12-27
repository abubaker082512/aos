from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.brain import agent_runtime


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def base_plan():
    return {
        "scope": "BUSINESS",
        "intent": "property_search",
        "response_language": "English",
        "memory_set": {},
        "memory_clear": [],
        "qualification": {},
        "action_name": "SEARCH_PROPERTIES",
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
    os.environ["AGENTOS_FAST_LOCAL_TEST"] = "true"

    props = [
        {
            "id": "p1",
            "title": "Marina View 2 Bedroom Apartment",
            "price": 125000,
            "currency": "AED",
            "bedrooms": 2,
            "bathrooms": 2,
        },
        {
            "id": "p2",
            "title": "Modern 2 Bedroom Apartment",
            "price": 125000,
            "currency": "AED",
            "bedrooms": 2,
            "bathrooms": 2,
        },
    ]

    current = {
        "intent": "property_search",
        "purpose": "RENT",
        "area": "Dubai Marina",
        "property_type": "apartment",
        "bedrooms": 2,
        "budget_max": 125000.0,
        "_system": {
            "last_shown_property_ids": ["p1", "p2"],
        },
    }

    loc = agent_runtime._deterministic_grounded_followup(
        plan=base_plan(),
        customer_message="i want to see location of first property",
        property_context=props,
        current_state=current,
    )
    require("first property location action", loc["action_name"] == "GET_PROPERTY_LOCATION")
    require("first property index", loc["action_arguments"]["property_index"] == 1)

    media = agent_runtime._deterministic_grounded_followup(
        plan=base_plan(),
        customer_message="show me media of second property",
        property_context=props,
        current_state=current,
    )
    require("second property media action", media["action_name"] == "GET_PROPERTY_MEDIA")
    require("second property index", media["action_arguments"]["property_index"] == 2)

    require(
        "3 bedroom update",
        agent_runtime._explicit_bedrooms_from_text(
            "anyother option in dubai marina with 3 bedroom"
        ) == 3,
    )

    require(
        "budget parsed after bedroom",
        agent_runtime._explicit_budget_from_text(
            "i want Penthouse for sale in JBR with 4 bedrooms and my budget is 6900000.00"
        ) == 6900000.0,
    )

    require(
        "4 bedrooms parsed",
        agent_runtime._explicit_bedrooms_from_text(
            "i want Penthouse for sale in JBR with 4 bedrooms and my budget is 6900000.00"
        ) == 4,
    )

    require(
        "changed requirements detected",
        agent_runtime._search_fields_changed(
            current,
            {
                "purpose": "SALE",
                "area": "JBR",
                "property_type": "penthouse",
                "bedrooms": 4,
                "budget_max": 6900000.0,
            },
        ),
    )

    print("")
    print("PASS")
    print("A11.3.2 state-transition contract passed.")


if __name__ == "__main__":
    main()
