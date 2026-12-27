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
    copied_template = {
        "scope":
            "BUSINESS|GENERAL_CONVERSATION|GENERAL_UTILITY|OUT_OF_SCOPE",

        "turn_type":
            "SOCIAL|BUSINESS|UTILITY|OUT_OF_SCOPE|HANDOFF|END",

        "intent":
            "semantic intent",

        "conversation_goal":
            "current goal",

        "business_continuity":
            (
                "KEEP_CONTEXT|CHANGE_BUSINESS_CONTEXT|"
                "NEW_BUSINESS_GOAL|NO_BUSINESS_CHANGE"
            ),

        "response_language":
            "language/style",

        "memory": {
            "set": {},
            "clear": [],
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
                (
                    "NONE|SEARCH_PROPERTIES|GET_PROPERTY_DETAILS|"
                    "GET_PROPERTY_MEDIA|WEATHER|CREATE_OR_LINK_LEAD|"
                    "HANDOFF|END"
                ),

            "arguments": {},
        },

        "reply":
            (
                "final customer-facing reply for "
                "NONE/HANDOFF/END; otherwise empty"
            ),

        "reason":
            "short reason",
    }

    require(
        "template echo must be detected",
        agent_runtime._looks_like_template_echo(
            copied_template
        ),
    )

    good_greeting = {
        "scope":
            "GENERAL_CONVERSATION",

        "turn_type":
            "SOCIAL",

        "intent":
            "greeting",

        "conversation_goal":
            "start a friendly conversation",

        "business_continuity":
            "NO_BUSINESS_CHANGE",

        "response_language":
            "English",

        "memory": {
            "set": {},
            "clear": [],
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

            "arguments": {},
        },

        "reply":
            "Hi! Nice to hear from you.",

        "reason":
            "The customer greeted the assistant.",
    }

    require(
        "real plan must not be marked template echo",
        not agent_runtime._looks_like_template_echo(
            good_greeting
        ),
    )

    plan = agent_runtime._normalize_plan(
        good_greeting
    )

    require(
        "greeting scope",
        plan["scope"]
        == "GENERAL_CONVERSATION",
    )

    require(
        "greeting turn",
        plan["turn_type"]
        == "SOCIAL",
    )

    require(
        "greeting reply",
        plan["reply"]
        == "Hi! Nice to hear from you.",
    )

    print("")
    print("PASS")
    print(
        "Phase 2H-A13.3 planner template-echo guard passed."
    )


if __name__ == "__main__":
    main()
