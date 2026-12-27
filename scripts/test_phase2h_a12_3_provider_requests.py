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


from backend.brain.context import build_tenant_brain_context
from backend.tenant import service as tenant_service


def main():
    tenant = tenant_service.ensure_workspace_ready(
        tenant_service.get_tenant_by_slug(
            "apex"
        )
    )

    context = build_tenant_brain_context(
        tenant,
        {
            "id": None,
            "full_name": "Test Visitor",
            "role": "PUBLIC",
            "permissions": [],
        },
    )

    prompts = [
        "Reply with one short greeting.",
        (
            "Return JSON only: "
            '{"scope":"GENERAL_CONVERSATION","intent":"customer_name",'
            '"response_language":"English","memory":{"set":{"customer_name":"Kashaf"},'
            '"clear":[]},"action":{"name":"NONE","arguments":{"property_id":null,'
            '"reference_number":null,"media_type":null,"location":null}},'
            '"reply":"Nice to meet you, Kashaf.","reason":"name provided"}'
        ),
    ]

    for index, prompt in enumerate(
        prompts,
        start=1,
    ):
        print("")
        print(
            f"TEST {index}"
        )

        result = context.provider.generate(
            prompt,
            structured=(
                index == 2
            ),
            max_tokens=200,
            temperature=0.2,
        )

        print(
            result
        )

    print("")
    print("PASS")
    print(
        "Configured provider accepted both plain and structured requests."
    )


if __name__ == "__main__":
    main()
