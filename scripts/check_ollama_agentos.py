from __future__ import annotations

import json
import urllib.error
import urllib.request


URL = "http://127.0.0.1:11434/api/tags"


def main():
    try:
        with urllib.request.urlopen(
            URL,
            timeout=5,
        ) as response:
            payload = json.loads(
                response.read().decode(
                    "utf-8"
                )
            )

    except urllib.error.URLError as exc:
        print("")
        print("OLLAMA UNREACHABLE")
        print("")
        print(
            "AgentOS cannot reach:"
        )
        print(URL)
        print("")
        print(
            "Start Ollama, then ensure qwen3:4b is installed."
        )
        print("")
        print(
            f"Underlying error: {exc}"
        )
        raise SystemExit(1)

    models = [
        item.get("name")
        for item in payload.get(
            "models",
            []
        )
    ]

    print("")
    print("OLLAMA REACHABLE")
    print("")
    print("Installed models:")

    for model in models:
        print(
            f"  - {model}"
        )

    if not any(
        str(model or "").startswith(
            "qwen3:4b"
        )
        for model in models
    ):
        print("")
        print(
            "WARNING: qwen3:4b is not installed."
        )
        print("")
        print(
            "Run: ollama pull qwen3:4b"
        )
        raise SystemExit(2)

    print("")
    print(
        "qwen3:4b is available."
    )


if __name__ == "__main__":
    main()
