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
    leaked = """
We are given:
The customer message: show me all properties
The semantic intent is: property_details
Current memory: {...}
The action taken: GET_PROPERTY_DETAILS
The tool result has 4 properties.

Steps:
1. We need to summarize them.
2. We should answer the customer.
"""

    require(
        "Internal reasoning must be blocked",
        agent_runtime._sanitize_customer_reply(
            leaked
        )
        == "",
    )

    explicit_final = """
Analysis:
We need to answer from the grounded set.
Final answer:
Here are the four matching properties.
"""

    require(
        "Explicit final answer should be extracted",
        agent_runtime._sanitize_customer_reply(
            explicit_final
        )
        == "Here are the four matching properties.",
    )

    details = agent_runtime._grounded_action_reply(
        action_name=
            agent_runtime.ACTION_DETAILS,
        tool_result={
            "selection":
                "ALL",

            "properties": [
                {
                    "title":
                        "Property A",
                    "bedrooms":
                        2,
                    "bathrooms":
                        3,
                    "price":
                        135000,
                    "currency":
                        "AED",
                },
                {
                    "title":
                        "Property B",
                    "bedrooms":
                        2,
                    "bathrooms":
                        2,
                    "price":
                        125000,
                    "currency":
                        "AED",
                },
                {
                    "title":
                        "Property C",
                    "bedrooms":
                        2,
                    "bathrooms":
                        2,
                    "price":
                        125000,
                    "currency":
                        "AED",
                },
            ],
        },
    )

    require(
        "All properties grounded list",
        "1. Property A"
        in details
        and "2. Property B"
        in details
        and "3. Property C"
        in details,
    )

    require(
        "Grounded list contains real prices",
        "135000 AED"
        in details
        and "125000 AED"
        in details,
    )

    clean = (
        "Property B is the cheaper option at AED 125,000."
    )

    require(
        "Normal customer reply passes",
        agent_runtime._sanitize_customer_reply(
            clean
        )
        == clean,
    )

    print("")
    print("PASS")
    print(
        "A11.2.7 clean multi-property response contract passed."
    )


if __name__ == "__main__":
    main()
