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
    plan = {
        "action_name":
            "NONE",

        "turn_type":
            "BUSINESS",

        "intent":
            "property_search",

        "qualification": {
            "next_question_field":
                "area",
        },
    }

    reply = agent_runtime._safe_customer_fallback(
        plan=plan,
        state={
            "purpose":
                "RENT",

            "property_type":
                "apartment",
        },
        tool_result=None,
        customer_message=
            "i want apartment for rent",
    )

    require(
        "area question fallback",
        bool(reply)
        and "area"
        in reply.lower(),
    )

    search_reply = agent_runtime._safe_customer_fallback(
        plan={
            "action_name":
                "SEARCH_PROPERTIES",

            "turn_type":
                "BUSINESS",

            "intent":
                "property_search",

            "qualification":
                {},
        },
        state={},
        tool_result={
            "properties": [
                {
                    "title":
                        "Modern 2 Bedroom Apartment",

                    "price":
                        125000,

                    "currency":
                        "AED",
                }
            ]
        },
        customer_message=
            "search in dubai marina",
    )

    require(
        "search fallback must be grounded/nonempty",
        bool(search_reply)
        and "125,000"
        in search_reply,
    )

    social_reply = agent_runtime._safe_customer_fallback(
        plan={
            "action_name":
                "NONE",

            "turn_type":
                "SOCIAL",

            "intent":
                "greeting",

            "qualification":
                {},
        },
        state={},
        tool_result=None,
        customer_message=
            "hi",
    )

    require(
        "social fallback nonempty",
        bool(
            social_reply
        ),
    )

    print("")
    print("PASS")
    print(
        "Phase 2H-A17 non-failing response contract passed."
    )


if __name__ == "__main__":
    main()
