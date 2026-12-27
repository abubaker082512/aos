from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(
        0,
        str(
            PROJECT_ROOT
        ),
    )


from backend.brain.context import build_tenant_brain_context
from backend.brain.providers.base import AIProviderError
from backend.tenant import service as tenant_service


def run_case(
    provider,
    label,
    prompt,
    *,
    structured,
):
    print("")
    print("=" * 68)
    print(label)
    print("=" * 68)

    try:
        result = provider.generate(
            prompt,
            structured=
                structured,
            max_tokens=300,
            temperature=0.2,
        )

        print(result)
        return True

    except AIProviderError as exc:
        print(
            "FAILED"
        )
        print(
            f"code: {exc.code}"
        )
        print(
            f"provider: {exc.provider}"
        )
        print(
            f"status_code: {exc.status_code}"
        )
        print(
            f"detail: {exc.detail}"
        )
        return False


def main():
    tenant = (
        tenant_service
        .ensure_workspace_ready(
            tenant_service
            .get_tenant_by_slug(
                "apex"
            )
        )
    )

    context = (
        build_tenant_brain_context(
            tenant,
            {
                "id": None,
                "full_name":
                    "Website Visitor",
                "role":
                    "PUBLIC",
                "permissions":
                    [],
            },
        )
    )

    provider = context.provider

    print(
        f"Provider: {provider.provider_name}"
    )
    print(
        f"Model: {provider.model_name}"
    )

    results = []

    results.append(
        run_case(
            provider,
            "CASE 1 — plain greeting",
            "Reply naturally to this customer: hi",
            structured=False,
        )
    )

    results.append(
        run_case(
            provider,
            "CASE 2 — structured customer name",
            """
Return JSON only.

Customer: my name is kashaf

Return:
{
  "scope": "GENERAL_CONVERSATION",
  "intent": "customer_name",
  "response_language": "English",
  "memory": {
    "set": {
      "customer_name": "Kashaf"
    },
    "clear": []
  },
  "action": {
    "name": "NONE",
    "arguments": {
      "property_id": null,
      "reference_number": null,
      "media_type": null,
      "location": null
    }
  },
  "reply": "Nice to meet you, Kashaf.",
  "reason": "Customer provided their name."
}
""".strip(),
            structured=True,
        )
    )

    results.append(
        run_case(
            provider,
            "CASE 3 — sequential property planning",
            """
Return JSON only.

Conversation:
Customer: hi
Assistant: Hi there! How can I help you today?
Customer: my name is kashaf
Assistant: Nice to meet you, Kashaf.
Customer: I want an apartment for rent.

Return a small AgentOS plan with:
scope, intent, response_language, memory, action, reply, reason.
""".strip(),
            structured=True,
        )
    )

    if all(
        results
    ):
        print("")
        print("PASS")
        print(
            "Ollama accepted plain and structured AgentOS requests."
        )
        return

    raise SystemExit(1)


if __name__ == "__main__":
    main()
