from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.brain import agent_runtime


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def main():
    incomplete = {
        "intent": "property_search",
        "purpose": "RENT",
        "area": "Dubai Marina",
    }

    missing = agent_runtime._missing_search_fields(
        incomplete
    )

    require(
        "bedrooms then budget required",
        missing == [
            "bedrooms",
            "budget_max",
        ],
    )

    plan = {
        "scope": agent_runtime.SCOPE_BUSINESS,
        "intent": "property_search",
        "response_language": "English",
        "memory_set": {},
        "memory_clear": [],
        "qualification": {},
        "action_name": agent_runtime.ACTION_SEARCH,
        "action_arguments": {},
        "reply": "",
        "reason": "",
    }

    validated = agent_runtime._validate_business_action(
        plan,
        incomplete,
    )

    require(
        "search blocked",
        validated["action_name"]
        == agent_runtime.ACTION_NONE,
    )

    require(
        "asks bedrooms first",
        "bedroom"
        in validated["reply"].lower(),
    )

    complete = {
        **incomplete,
        "bedrooms": 2,
        "budget_max": 130000,
    }

    validated_complete = agent_runtime._validate_business_action(
        {
            **plan,
            "action_name": agent_runtime.ACTION_NONE,
        },
        complete,
    )

    require(
        "complete qualification searches",
        validated_complete["action_name"]
        == agent_runtime.ACTION_SEARCH,
    )

    context = [
        {"id": "a", "reference_number": "P1", "title": "First"},
        {"id": "b", "reference_number": "P2", "title": "Second"},
    ]

    second = agent_runtime._select_from_context(
        context,
        {
            "property_index": 2,
        },
    )

    require(
        "second property resolution",
        second["id"] == "b",
    )

    require(
        "ambiguous multi property should not guess",
        agent_runtime._select_from_context(
            context,
            {},
        ) is None,
    )


    require(
        "plain budget number",
        agent_runtime._parse_human_number(
            "180000.00"
        )
        == 180000.0,
    )

    require(
        "k budget number",
        agent_runtime._parse_human_number(
            "180k"
        )
        == 180000.0,
    )

    require(
        "AED formatted budget",
        agent_runtime._parse_human_number(
            "AED 180,000"
        )
        == 180000.0,
    )

    require(
        "million shorthand",
        agent_runtime._parse_human_number(
            "1.5m"
        )
        == 1500000.0,
    )

    require(
        "bedroom number",
        agent_runtime._parse_human_number(
            "3"
        )
        == 3.0,
    )

    previous = {
        "_system": {
            "last_question_field": "budget_max",
        }
    }

    bound = agent_runtime._bind_short_answer_from_context(
        plan={
            "memory_set": {},
        },
        current_state=previous,
        customer_message="180k",
    )

    require(
        "budget contextual binding",
        bound["memory_set"]["budget_max"]
        == 180000.0,
    )

    print("")
    print("PASS")
    print("A11.2 mature Agent qualification/context contract passed.")


if __name__ == "__main__":
    main()
