from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]

if str(
    PROJECT_ROOT
) not in sys.path:
    sys.path.insert(
        0,
        str(
            PROJECT_ROOT
        ),
    )


from backend.brain.channels import website_memory


def check(
    label,
    actual,
    expected,
):
    if actual != expected:
        raise AssertionError(
            f"{label}: expected {expected!r}, got {actual!r}"
        )


def main():
    state = {
        "intent": "property_search",
        "purpose": "RENT",
        "area": "Dubai Marina",
        "property_type": "apartment",
        "bedrooms": 3,
        "budget_max": 180000,
    }

    updates, clear_fields = (
        website_memory
        ._explicit_state_controls(
            current_state=state,
            history=[
                {
                    "role":
                        "ASSISTANT",

                    "content":
                        (
                            "Would you like to adjust "
                            "your bedroom count to 2?"
                        ),
                }
            ],
            customer_message=
                "yes adjust count to 2",
        )
    )

    check(
        "contextual correction",
        updates.get(
            "bedrooms"
        ),
        2,
    )

    updates, clear_fields = (
        website_memory
        ._explicit_state_controls(
            current_state=state,
            history=[],
            customer_message=
                (
                    "return all apartments for rent "
                    "in Dubai Marina"
                ),
        )
    )

    if "bedrooms" not in clear_fields:
        raise AssertionError(
            "broad search must clear bedrooms"
        )

    updates, clear_fields = (
        website_memory
        ._explicit_state_controls(
            current_state=state,
            history=[],
            customer_message=
                (
                    "forget previous requirements and "
                    "now moving to Dubai Marina apartment"
                ),
        )
    )

    if "bedrooms" not in clear_fields:
        raise AssertionError(
            "reset must clear bedrooms"
        )

    explicit = (
        website_memory
        ._explicit_fact_fallback(
            (
                "I need a 3 bedroom apartment "
                "in JBR for rent around 180k."
            )
        )
    )

    check(
        "JBR area",
        explicit.get(
            "area"
        ),
        "JBR",
    )

    explicit = (
        website_memory
        ._explicit_fact_fallback(
            (
                "I want to buy a 4 bedroom apartment "
                "in Downtown Dubai around 4.5 million."
            )
        )
    )

    check(
        "Downtown area",
        explicit.get(
            "area"
        ),
        "Downtown Dubai",
    )

    check(
        "Downtown bedrooms",
        explicit.get(
            "bedrooms"
        ),
        4,
    )

    check(
        "Downtown purpose",
        explicit.get(
            "purpose"
        ),
        "SALE",
    )

    check(
        "Downtown budget",
        explicit.get(
            "budget_max"
        ),
        4500000,
    )

    explicit = (
        website_memory
        ._explicit_fact_fallback(
            "my name is kashaf"
        )
    )

    check(
        "customer name",
        explicit.get(
            "customer_name"
        ),
        "Kashaf",
    )

    print("")
    print("PASS")
    print(
        "Phase 2H-A10 correction/reset/"
        "broadening tests passed."
    )


if __name__ == "__main__":
    main()
