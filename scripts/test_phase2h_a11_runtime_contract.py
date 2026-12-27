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


def check(label, actual, expected):
    if actual != expected:
        raise AssertionError(
            f"{label}: expected {expected!r}, got {actual!r}"
        )


def main():
    plan = agent_runtime._normalize_plan({
        "scope": "business",
        "intent": "property_search",
        "response_language": "Roman Urdu",
        "memory": {
            "set": {
                "purpose": "rent",
                "bedrooms": 2,
                "budget_max": 130000,
                "customer_name": "Kashaf",
            },
            "clear": ["community"],
        },
        "action": {
            "name": "SEARCH_PROPERTIES",
            "arguments": {},
        },
        "reply": "",
        "reason": "Customer gave enough search criteria.",
    })

    check(
        "scope",
        plan["scope"],
        "BUSINESS",
    )

    check(
        "language",
        plan["response_language"],
        "Roman Urdu",
    )

    check(
        "purpose",
        plan["memory_set"]["purpose"],
        "RENT",
    )

    check(
        "bedrooms",
        plan["memory_set"]["bedrooms"],
        2,
    )

    check(
        "action",
        plan["action_name"],
        "SEARCH_PROPERTIES",
    )

    state = agent_runtime.apply_memory_plan(
        {
            "area": "JBR",
            "community": "Rimal",
            "bedrooms": 3,
        },
        {
            "area": "Dubai Marina",
            "bedrooms": 2,
        },
        [
            "community",
        ],
    )

    check(
        "new area",
        state["area"],
        "Dubai Marina",
    )

    check(
        "new bedrooms",
        state["bedrooms"],
        2,
    )

    check(
        "community cleared",
        "community" in state,
        False,
    )

    print("")
    print("PASS")
    print(
        "Phase 2H-A11 Brain-first runtime contract is valid."
    )


if __name__ == "__main__":
    main()
