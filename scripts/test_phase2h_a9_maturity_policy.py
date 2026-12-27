from __future__ import annotations

"""
Phase 2H-A9 behavioral regression checklist.

Run the normal Website Brain manually or through the existing A8 test.
This script is intentionally lightweight and validates module imports
and the most important deterministic client rules without requiring
temporary media files.
"""

from backend.brain.channels import website_maturity


def check(label, condition):
    if not condition:
        raise AssertionError(label)


def main():
    state = {
        "intent": "property_search",
        "area": "Dubai Marina",
        "property_type": "apartment",
        "purpose": "RENT",
        "bedrooms": 2,
        "budget_max": 130000,
        "_system": {
            "last_search_count": 2,
            "last_shown_property_ids": [
                "11111111-1111-1111-1111-111111111111",
                "22222222-2222-2222-2222-222222222222",
            ],
        },
    }

    staged = website_maturity.set_stage(
        state,
        website_maturity.STAGE_VALUE_PROVIDED,
    )

    check(
        "stage should persist",
        staged["_system"]["conversation_stage"]
        == website_maturity.STAGE_VALUE_PROVIDED,
    )

    check(
        "media request must not be classified as proceed fallback",
        website_maturity._fallback_intent(
            "Can I see the pictures?"
        )
        == website_maturity.FOLLOWUP_NONE,
    )

    check(
        "viewing should be contact-ready",
        website_maturity._fallback_intent(
            "Can you arrange a viewing?"
        )
        == website_maturity.FOLLOWUP_VIEWING,
    )

    check(
        "interest should not immediately force contact",
        website_maturity._fallback_intent(
            "I like the second one."
        )
        == website_maturity.FOLLOWUP_INTEREST,
    )

    check(
        "requirement refinement returns to normal flow",
        website_maturity._fallback_intent(
            "Actually make it 3 bedrooms."
        )
        == website_maturity.FOLLOWUP_REFINE,
    )

    print("PASS")
    print(
        "Phase 2H-A9 maturity policy basic checks passed."
    )


if __name__ == "__main__":
    main()
