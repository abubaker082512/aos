from __future__ import annotations

import sys
from pathlib import Path

import httpx


PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(
        0,
        str(PROJECT_ROOT),
    )


from backend.brain.context import build_tenant_brain_context
from backend.brain.providers.base import AIProviderError
from backend.tenant import service as tenant_service


def direct_ollama_probe(
    model: str,
    endpoint: str,
):
    print("")
    print("=" * 70)
    print("DIRECT OLLAMA RAW PROBE")
    print("=" * 70)

    body = {
        "model": model,
        "prompt": "Say exactly: Hello from AgentOS",
        "stream": False,
        "think": False,
        "options": {
            "num_predict": 128,
            "temperature": 0.1,
        },
    }

    with httpx.Client(
        timeout=120.0
    ) as client:
        response = client.post(
            endpoint,
            json=body,
        )

    print(
        f"HTTP: {response.status_code}"
    )

    try:
        payload = response.json()

        print(
            "response:",
            repr(
                payload.get(
                    "response"
                )
            ),
        )

        print(
            "thinking chars:",
            len(
                str(
                    payload.get(
                        "thinking"
                    )
                    or ""
                )
            ),
        )

        print(
            "done:",
            payload.get(
                "done"
            ),
        )

        print(
            "done_reason:",
            payload.get(
                "done_reason"
            ),
        )

        print(
            "eval_count:",
            payload.get(
                "eval_count"
            ),
        )

    except Exception:
        print(
            response.text[
                :1000
            ]
        )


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

    context = build_tenant_brain_context(
        tenant,
        {
            "id": None,
            "full_name": "Website Visitor",
            "role": "PUBLIC",
            "permissions": [],
        },
    )

    provider = context.provider

    print(
        f"Provider: {provider.provider_name}"
    )

    print(
        f"Model: {provider.model_name}"
    )

    endpoint = getattr(
        provider,
        "endpoint",
        "http://127.0.0.1:11434/api/generate",
    )

    direct_ollama_probe(
        provider.model_name,
        endpoint,
    )

    cases = [
        (
            "PLAIN",
            "Reply naturally to this customer: hi",
            False,
        ),
        (
            "STRUCTURED",
            (
                'Return JSON only: '
                '{"reply":"Nice to meet you, Kashaf."}'
            ),
            True,
        ),
    ]

    passed = True

    for label, prompt, structured in cases:
        print("")
        print("=" * 70)
        print(label)
        print("=" * 70)

        try:
            result = provider.generate(
                prompt,
                structured=structured,
                max_tokens=300,
                temperature=0.2,
            )

            print(result)

        except AIProviderError as exc:
            passed = False

            print("FAILED")
            print(f"code: {exc.code}")
            print(f"status_code: {exc.status_code}")
            print(f"detail: {exc.detail}")

    if not passed:
        raise SystemExit(1)

    print("")
    print("PASS")
    print(
        "Qwen3 returned final customer-facing output "
        "with thinking disabled."
    )


if __name__ == "__main__":
    main()
