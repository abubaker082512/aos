from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.brain import agent_runtime


class FakeProvider:
    provider_name = "ollama"
    model_name = "qwen3:4b"

    def __init__(self, response):
        self.response = response

    def generate(self, prompt, *, structured=False, max_tokens=0, temperature=0):
        return self.response


class Context:
    def __init__(self, response):
        self.provider = FakeProvider(response)


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def main():
    state = {
        "intent": "property_search",
        "purpose": "SALE",
        "area": "Palm Jumeirah",
        "property_type": "villa",
        "bedrooms": 2,
        "budget_max": 22000000.0,
        "_system": {
            "focused_property_id": "villa-1",
            "last_shown_property_ids": ["villa-1"],
        },
    }

    plan = {
        "scope": "BUSINESS",
        "intent": "property_details",
        "response_language": "English",
        "memory_set": {},
        "memory_clear": [],
        "qualification": {},
        "action_name": "GET_PROPERTY_DETAILS",
        "action_arguments": {
            "property_id": "villa-1",
            "reference_number": None,
            "property_index": 1,
            "selection": "ONE",
            "selection_direction": None,
            "media_type": None,
            "location": None,
        },
        "reply": "",
        "reason": "stale focused property",
    }

    repaired = agent_runtime._repair_ambiguous_search_transition(
        context=Context('{"mode":"OTHER","set":{},"clear":[]}'),
        plan=plan,
        current_state=state,
        customer_message="my budget is changed to 240000.00",
    )

    require("budget correction", repaired["memory_set"]["budget_max"] == 240000.0)
    require("stale details cleared", repaired["action_name"] == "NONE")
    require("transition marked", repaired.get("_search_transition") is True)

    updated = agent_runtime.apply_memory_plan(
        state,
        repaired["memory_set"],
        repaired["memory_clear"],
    )

    require("purpose preserved", updated["purpose"] == "SALE")
    require("area preserved", updated["area"] == "Palm Jumeirah")
    require("bedrooms preserved", updated["bedrooms"] == 2)
    require("new budget active", updated["budget_max"] == 240000.0)

    validated = agent_runtime._validate_business_action(repaired, updated)
    require("new search executes", validated["action_name"] == "SEARCH_PROPERTIES")

    reply = agent_runtime._grounded_action_reply(
        action_name="GET_PROPERTY_DETAILS",
        tool_result={
            "property": {
                "title": "Palm Jumeirah 4 Bedroom Villa",
                "bedrooms": 4,
                "bathrooms": 6,
                "size": 7200,
                "size_unit": "sqft",
                "price": 22000000,
                "currency": "AED",
            }
        },
    )

    require("real 4 bedrooms preserved", "4 bedrooms" in reply)
    require("2-bedroom search memory not injected", "2 bedrooms" not in reply)
    require("real price preserved", "22,000,000 AED" in reply)

    print("PASS")
    print("A11.2.9 search-correction + grounded-details contract passed.")


if __name__ == "__main__":
    main()
