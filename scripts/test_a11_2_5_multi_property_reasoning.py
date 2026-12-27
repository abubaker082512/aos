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


class FakeProvider:
    provider_name = "ollama"
    model_name = "qwen3:4b"

    def __init__(self, response):
        self.response = response

    def generate(
        self,
        prompt,
        *,
        structured=False,
        max_tokens=0,
        temperature=0,
    ):
        return self.response


class Context:
    def __init__(self, response):
        self.provider = FakeProvider(
            response
        )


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
    properties = [
        {
            "id": "p1",
            "title": "Property A",
            "price": 135000,
            "bedrooms": 2,
            "bathrooms": 3,
            "furnishing": "FURNISHED",
        },
        {
            "id": "p2",
            "title": "Property B",
            "price": 125000,
            "bedrooms": 2,
            "bathrooms": 2,
            "furnishing": "UNFURNISHED",
        },
        {
            "id": "p3",
            "title": "Property C",
            "price": 125000,
            "bedrooms": 2,
            "bathrooms": 2,
            "furnishing": "SEMI_FURNISHED",
        },
    ]

    media_plan = agent_runtime._repair_grounded_followup_action(
        context=Context(
            '{"action":"MEDIA","selection":"ONE","property_index":2,'
            '"reason":"Property 2 is the selected cheaper option."}'
        ),
        plan=base_plan(),
        customer_message=
            "show me media of the cheaper property",
        property_context=
            properties,
        current_state={},
    )

    require(
        "media action",
        media_plan["action_name"]
        == "GET_PROPERTY_MEDIA",
    )

    require(
        "property index 2",
        media_plan["action_arguments"]["property_index"]
        == 2,
    )

    comparison = agent_runtime._repair_grounded_followup_action(
        context=Context(
            '{"action":"DETAILS","selection":"ALL","property_index":null,'
            '"reason":"Customer wants comparison across results."}'
        ),
        plan=base_plan(),
        customer_message=
            "which one is best for my budget?",
        property_context=
            properties,
        current_state={},
    )

    require(
        "details comparison",
        comparison["action_name"]
        == "GET_PROPERTY_DETAILS",
    )

    require(
        "all selection",
        comparison["action_arguments"]["selection"]
        == "ALL",
    )

    ordinal = agent_runtime._resolve_grounded_property_reference(
        plan={
            **base_plan(),
            "action_name": "GET_PROPERTY_MEDIA",
        },
        customer_message=
            "show me media of second property",
        current_state={},
        property_context=
            properties,
    )

    require(
        "ordinal second property",
        ordinal["action_arguments"]["property_index"]
        == 2,
    )

    print("")
    print("PASS")
    print(
        "A11.2.5 multi-property reasoning contract passed."
    )


if __name__ == "__main__":
    main()
