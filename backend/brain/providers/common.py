from __future__ import annotations

import re


def clean_model_output(text: str) -> str:
    text = str(text or "").strip()

    # Complete thinking blocks
    text = re.sub(
        r"<think\b[^>]*>.*?</think>",
        "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    ).strip()

    # Orphan closing tag: keep only final user-facing part
    if re.search(r"</think\s*>", text, flags=re.IGNORECASE):
        text = re.split(
            r"</think\s*>",
            text,
            flags=re.IGNORECASE,
        )[-1].strip()

    # Orphan opening tag
    text = re.sub(
        r"<think\b[^>]*>.*$",
        "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    ).strip()

    text = re.sub(
        r"</?think\b[^>]*>",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()

    return text
