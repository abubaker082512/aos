from __future__ import annotations

import os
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


class FakeProvider:
    provider_name = "ollama"
    model_name = "qwen3:4b"

    def __init__(
        self,
        response,
    ):
        self.response = response
        self.calls = 0

    def generate(
        self,
        prompt,
        *,
        structured=False,
        max_tokens=0,
        temperature=0,
    ):
        self.calls += 1
        return self.response


class Context:
    def __init__(
        self,
        response,
    ):
        self.provider = FakeProvider(
            response
        )


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def main():
    os.environ[
        "AGENTOS_FAST_LOCAL_TEST"
    ] = "true"

    valid_plan = (
        '{"scope":"BUSINESS","intent":"property_search",'
        '"response_language":"English",'
        '"memory":{"set":{"purpose":"RENT","area":"JBR",'
        '"bedrooms":3,"budget_max":180000},"clear":[]},'
        '"qualification":{"missing_fields":[],'
        '"next_question_field":null,"ready_for_search":true},'
        '"action":{"name":"SEARCH_PROPERTIES","arguments":{'
        '"property_id":null,"reference_number":null,'
        '"property_index":null,"selection":null,'
        '"selection_direction":null,"media_type":null,'
        '"location":null}},'
        '"reply":"","reason":"ready"}'
    )

    context = Context(
        valid_plan
    )

    payload = agent_runtime._generate_plan_with_recovery(
        context=context,
        full_prompt="full prompt",
        recovery_prompt="recovery prompt",
        state={},
        customer_message=
            "3 bedrooms, budget 180k",
        property_context=[],
    )

    require(
        "Valid local plan parsed",
        payload[
            "action"
        ][
            "name"
        ]
        == "SEARCH_PROPERTIES",
    )

    require(
        "Normal local planner should use one model call",
        context.provider.calls
        == 1,
    )

    require(
        "Fast local context detection",
        agent_runtime._fast_local_enabled_for_context(
            context
        )
        is True,
    )

    search_reply = agent_runtime._fast_local_grounded_reply(
        plan={
            "provider":
                "ollama",
            "model":
                "qwen3:4b",
            "action_name":
                "SEARCH_PROPERTIES",
            "intent":
                "property_search",
            "action_arguments":
                {},
        },
        tool_result={
            "properties": [
                {
                    "title":
                        "JBR Test Apartment",
                    "price":
                        180000,
                    "currency":
                        "AED",
                }
            ]
        },
    )

    require(
        "Search has grounded no-LLM reply",
        bool(
            search_reply
        )
        and "JBR Test Apartment"
        in search_reply,
    )

    # Complex comparisons intentionally still return None so the Brain can
    # reason over multiple grounded rows.
    comparison_reply = agent_runtime._fast_local_grounded_reply(
        plan={
            "provider":
                "ollama",
            "model":
                "qwen3:4b",
            "action_name":
                "GET_PROPERTY_DETAILS",
            "intent":
                "property_comparison",
            "action_arguments": {
                "selection":
                    "ALL",
            },
        },
        tool_result={
            "selection":
                "ALL",
            "properties": [
                {
                    "title":
                        "A",
                    "price":
                        100000,
                },
                {
                    "title":
                        "B",
                    "price":
                        120000,
                },
            ],
        },
    )

    require(
        "Complex comparison still uses Brain",
        comparison_reply
        is None,
    )

    print("")
    print("PASS")
    print(
        "A11.2.8 fast local runtime contract passed."
    )


if __name__ == "__main__":
    main()
