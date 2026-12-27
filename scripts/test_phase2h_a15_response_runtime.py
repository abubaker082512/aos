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
    greeting_payload = {
        "scope": "BUSINESS",
        "turn_type": "BUSINESS",
        "intent": "WELCOME",
        "conversation_goal": "start conversation",
        "business_continuity": "NO_BUSINESS_CHANGE",
        "response_language": "English",
        "memory": {
            "set": {},
            "clear": [],
        },
        "qualification": {
            "enough_for_action": False,
            "missing_fields": [],
            "next_question_field": None,
            "next_question_reason": "",
        },
        "action": {
            "name": "NONE",
            "arguments": {},
        },
        "reply": "Hello! Nice to meet you.",
        "reason": "Greeting.",
    }

    normalized = agent_runtime._normalize_plan(
        greeting_payload
    )

    require(
        "WELCOME intent should normalize to SOCIAL",
        normalized["turn_type"]
        == "SOCIAL",
    )

    require(
        "WELCOME intent should normalize to general conversation",
        normalized["scope"]
        == "GENERAL_CONVERSATION",
    )

    business_payload = {
        "scope": "BUSINESS",
        "turn_type": "BUSINESS",
        "intent": "property_search",
        "conversation_goal": "find rental apartment",
        "business_continuity": "KEEP_CONTEXT",
        "response_language": "English",
        "memory": {
            "set": {
                "intent": "property_search",
                "purpose": "RENT",
                "property_type": "apartment",
            },
            "clear": [],
        },
        "qualification": {
            "enough_for_action": False,
            "missing_fields": ["area"],
            "next_question_field": "area",
            "next_question_reason": "location is required",
        },
        "action": {
            "name": "NONE",
            "arguments": {},
        },
        "reply": "",
        "reason": "Need location.",
    }

    normalized_business = agent_runtime._normalize_plan(
        business_payload
    )

    require(
        "property search remains business",
        normalized_business["scope"]
        == "BUSINESS",
    )

    require(
        "area should be the next question",
        normalized_business[
            "qualification"
        ][
            "next_question_field"
        ]
        == "area",
    )

    compact = agent_runtime._compact_response_prompt(
        tenant={
            "business_name":
                "Apex Realty"
        },
        plan={
            "turn_type":
                "BUSINESS",
            "conversation_goal":
                "find rental apartment",
            "response_language":
                "English",
            "action_name":
                "NONE",
            "qualification": {
                "next_question_field":
                    "area",
            },
        },
        state={
            "purpose":
                "RENT",
            "property_type":
                "apartment",
        },
        customer_message=
            "i want apartment for rent",
        tool_result=None,
    )

    require(
        "final response prompt must not require JSON",
        '{"reply"'
        not in compact,
    )

    require(
        "final response prompt should require plain text",
        "final customer-facing text"
        in compact.lower(),
    )

    print("")
    print("PASS")
    print(
        "Phase 2H-A15 response-runtime contract passed."
    )


if __name__ == "__main__":
    main()
