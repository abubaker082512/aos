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
    previous = {
        "intent": "property_search",
        "purpose": "RENT",
        "property_type": "apartment",
    }

    updated = {
        **previous,
        "area": "JBR",
    }

    plan = {
        "scope": "BUSINESS",
        "turn_type": "BUSINESS",
        "intent": "property_search",
        "response_language": "English",
        "memory_set": {
            "area": "JBR",
            "property_type": "apartment",
        },
        "memory_clear": [],
        "qualification": {
            "ready_for_search": False,
            "missing_fields": ["budget_max"],
            "next_question_field": "budget_max",
        },
        "action_name": "NONE",
        "action_arguments": {},
        "reply": "What is your budget?",
        "reason": "Budget would help.",
    }

    validated = agent_runtime._validate_plan(
        plan=plan,
        current_state=previous,
        updated_state=updated,
    )

    require(
        "optional budget must not block initial JBR rental search",
        validated["action_name"] == "SEARCH_PROPERTIES",
    )

    # A numeric budget answer should normalize correctly when the Brain
    # assigns it to budget_max.
    memory = agent_runtime._normalize_memory_set({
        "budget_max": "180000.00",
    })

    require(
        "numeric budget normalization",
        memory.get("budget_max") == 180000.0,
    )

    one = agent_runtime._grounded_fallback_reply(
        plan={"action_name": "SEARCH_PROPERTIES"},
        tool_result={
            "properties": [
                {
                    "title": "Furnished 3 Bedroom Apartment in JBR",
                    "price": 180000,
                    "currency": "AED",
                }
            ]
        },
    )

    require(
        "one real result must never become 'several'",
        "several" not in one.lower()
        and "one" in one.lower(),
    )

    social_state = {
        "intent": "property_search",
        "purpose": "RENT",
        "property_type": "apartment",
        "area": "JBR",
        "bedrooms": 3,
    }

    social_plan = {
        "scope": "GENERAL_CONVERSATION",
        "turn_type": "SOCIAL",
        "intent": "small_talk",
        "response_language": "English",
        "memory_set": {},
        "memory_clear": [],
        "qualification": {
            "ready_for_search": False,
            "missing_fields": [],
            "next_question_field": None,
        },
        "action_name": "NONE",
        "action_arguments": {},
        "reply": "I'm doing well, thanks! How about you?",
        "reason": "Social turn.",
    }

    social_updated = dict(social_state)

    validated_social = agent_runtime._validate_plan(
        plan=social_plan,
        current_state=social_state,
        updated_state=social_updated,
    )

    require(
        "social turn must not search just because memory is complete",
        validated_social["action_name"] == "NONE",
    )

    require(
        "social turn preserves business memory",
        social_updated["bedrooms"] == 3
        and social_updated["area"] == "JBR",
    )

    print("")
    print("PASS")
    print("Phase 2H-A11.1 mature Brain contract passed.")


if __name__ == "__main__":
    main()
