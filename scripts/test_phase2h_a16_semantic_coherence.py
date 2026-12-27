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


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def main():
    contradictory_business = {
        "scope":
            "GENERAL_CONVERSATION",

        "turn_type":
            "SOCIAL",

        "intent":
            "greeting",

        "conversation_goal":
            "find an apartment for rent",

        "business_continuity":
            "KEEP_CONTEXT",

        "response_language":
            "English",

        "memory": {
            "set": {
                "intent":
                    "property_search",

                "purpose":
                    "RENT",

                "property_type":
                    "apartment",
            },

            "clear":
                [],
        },

        "qualification": {
            "enough_for_action":
                False,

            "missing_fields":
                [
                    "area",
                ],

            "next_question_field":
                "area",

            "next_question_reason":
                "Location is needed before searching.",
        },

        "action": {
            "name":
                "NONE",

            "arguments":
                {},
        },

        "reply":
            (
                "Sure! Which area or neighborhood "
                "would you prefer?"
            ),

        "reason":
            "Need location.",
    }

    plan = agent_runtime._normalize_plan(
        contradictory_business
    )

    require(
        "structured business evidence must override stale social scope",
        plan["scope"]
        == "BUSINESS",
    )

    require(
        "structured business evidence must override stale social turn",
        plan["turn_type"]
        == "BUSINESS",
    )

    require(
        "stale greeting intent must be repaired",
        plan["intent"]
        == "property_search",
    )

    require(
        "area remains the next question",
        plan["qualification"][
            "next_question_field"
        ]
        == "area",
    )

    real_social = {
        "scope":
            "BUSINESS",

        "turn_type":
            "BUSINESS",

        "intent":
            "WELCOME",

        "conversation_goal":
            "start conversation",

        "business_continuity":
            "NO_BUSINESS_CHANGE",

        "response_language":
            "English",

        "memory": {
            "set":
                {},

            "clear":
                [],
        },

        "qualification": {
            "enough_for_action":
                False,

            "missing_fields":
                [],

            "next_question_field":
                None,

            "next_question_reason":
                "",
        },

        "action": {
            "name":
                "NONE",

            "arguments":
                {},
        },

        "reply":
            "Hello! Nice to meet you.",

        "reason":
            "Greeting.",
    }

    social_plan = agent_runtime._normalize_plan(
        real_social
    )

    require(
        "real greeting remains social",
        social_plan["scope"]
        == "GENERAL_CONVERSATION",
    )

    require(
        "real greeting turn remains social",
        social_plan["turn_type"]
        == "SOCIAL",
    )

    print("")
    print("PASS")
    print(
        "Phase 2H-A16 semantic coherence contract passed."
    )


if __name__ == "__main__":
    main()
