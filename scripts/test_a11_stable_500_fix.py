from __future__ import annotations

import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4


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
    raw = {
        "id": uuid4(),
        "price": Decimal("125000.00"),
        "updated_at": datetime(2026, 10, 3, 12, 0, 0),
    }

    safe = agent_runtime._json_safe(
        raw
    )

    require(
        "UUID must serialize to string",
        isinstance(
            safe["id"],
            str,
        ),
    )

    require(
        "Decimal must serialize",
        safe["price"]
        in {
            125000,
            125000.0,
        },
    )

    require(
        "datetime must serialize",
        isinstance(
            safe["updated_at"],
            str,
        ),
    )

    incomplete = {
        "scope": "BUSINESS",
        "intent": "property_search",
        "response_language": "English",
        "memory_set": {},
        "memory_clear": [],
        "action_name": "SEARCH_PROPERTIES",
        "action_arguments": {},
        "reply": "",
        "reason": "",
    }

    state = {
        "intent": "property_search",
        "area": "Dubai Marina",
        "property_type": "apartment",
    }

    validated = agent_runtime._validate_business_action(
        incomplete,
        state,
    )

    require(
        "Missing rent/buy must block premature search",
        validated["action_name"]
        == "NONE",
    )

    require(
        "Must ask rent or buy",
        "rent or buy"
        in validated["reply"].lower(),
    )

    complete = {
        **state,
        "purpose": "RENT",
    }

    validated_complete = agent_runtime._validate_business_action(
        {
            **incomplete,
            "action_name":
                "SEARCH_PROPERTIES",
        },
        complete,
    )

    require(
        "Complete search remains search",
        validated_complete["action_name"]
        == "SEARCH_PROPERTIES",
    )

    one = agent_runtime._grounded_search_reply({
        "properties": [
            {
                "title": "Modern 2 Bedroom Apartment",
                "price": 125000,
                "currency": "AED",
            }
        ]
    })

    require(
        "One result cannot say several",
        "several"
        not in one.lower(),
    )

    print("")
    print("PASS")
    print(
        "A11 stable Website Brain regression passed."
    )


if __name__ == "__main__":
    main()
