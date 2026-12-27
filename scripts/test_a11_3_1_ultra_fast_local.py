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


class FakeConn:
    def execute(
        self,
        query,
        params=None,
    ):
        return self

    def fetchall(
        self,
    ):
        return [
            {
                "area":
                    "Dubai Marina",
            },
            {
                "area":
                    "JBR",
            },
            {
                "area":
                    "Downtown Dubai",
            },
        ]


class FakeTenantConn:
    def __enter__(
        self,
    ):
        return FakeConn()

    def __exit__(
        self,
        *args,
    ):
        return False


def fake_tenant_conn(
    tenant,
):
    return FakeTenantConn()


def require(
    label,
    condition,
):
    if not condition:
        raise AssertionError(
            label
        )


def main():
    os.environ[
        "AGENTOS_FAST_LOCAL_TEST"
    ] = "true"

    original_conn = (
        agent_runtime.tenant_conn
    )

    agent_runtime.tenant_conn = (
        fake_tenant_conn
    )

    try:
        tenant = {
            "business_name":
                "Apex Realty",
        }

        greeting = (
            agent_runtime
            ._fast_local_qualification_plan(
                tenant=tenant,
                state={},
                customer_message=
                    "hi my name is tehniyat",
                provider=
                    "ollama",
                model=
                    "qwen3:4b",
            )
        )

        require(
            "name greeting fast lane",
            greeting[
                "memory_set"
            ][
                "customer_name"
            ]
            == "Tehniyat",
        )

        require(
            "no tool greeting",
            greeting[
                "action_name"
            ]
            == "NONE",
        )

        initial = (
            agent_runtime
            ._fast_local_qualification_plan(
                tenant=tenant,
                state={},
                customer_message=
                    "i want apartment in dubai marina",
                provider=
                    "ollama",
                model=
                    "qwen3:4b",
            )
        )

        require(
            "area extracted from real inventory",
            initial[
                "memory_set"
            ][
                "area"
            ]
            == "Dubai Marina",
        )

        require(
            "property type",
            initial[
                "memory_set"
            ][
                "property_type"
            ]
            == "apartment",
        )

        require(
            "asks purpose next",
            initial[
                "qualification"
            ][
                "next_question_field"
            ]
            == "purpose",
        )

        state = {
            "intent":
                "property_search",
            "area":
                "Dubai Marina",
            "property_type":
                "apartment",
            "_system": {
                "last_question_field":
                    "purpose",
            },
        }

        rent = (
            agent_runtime
            ._fast_local_qualification_plan(
                tenant=tenant,
                state=state,
                customer_message=
                    "rent",
                provider=
                    "ollama",
                model=
                    "qwen3:4b",
            )
        )

        require(
            "rent captured",
            rent[
                "memory_set"
            ][
                "purpose"
            ]
            == "RENT",
        )

        require(
            "does not ask area again",
            rent[
                "qualification"
            ][
                "next_question_field"
            ]
            == "bedrooms",
        )

        state.update({
            "purpose":
                "RENT",
            "_system": {
                "last_question_field":
                    "bedrooms",
            },
        })

        bedrooms = (
            agent_runtime
            ._fast_local_qualification_plan(
                tenant=tenant,
                state=state,
                customer_message=
                    "2",
                provider=
                    "ollama",
                model=
                    "qwen3:4b",
            )
        )

        require(
            "bedrooms captured",
            bedrooms[
                "memory_set"
            ][
                "bedrooms"
            ]
            == 2,
        )

        require(
            "asks budget next",
            bedrooms[
                "qualification"
            ][
                "next_question_field"
            ]
            == "budget_max",
        )

        print("")
        print("PASS")
        print(
            "A11.3.1 ultra-fast local qualification contract passed."
        )

    finally:
        agent_runtime.tenant_conn = (
            original_conn
        )


if __name__ == "__main__":
    main()
