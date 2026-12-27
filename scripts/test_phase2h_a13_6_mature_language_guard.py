from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


from backend.brain import agent_runtime


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def main():
    require(
        "English/Chinese mismatch must be detected",
        not agent_runtime._reply_script_compatible(
            "hi",
            "你好！我是Apex Realty的AI助手。有什么我可以帮您吗？",
        ),
    )

    require(
        "English/English should pass",
        agent_runtime._reply_script_compatible(
            "how are you",
            "I'm doing well, thanks! How about you?",
        ),
    )

    require(
        "Chinese reply with English brand should pass",
        agent_runtime._reply_script_compatible(
            "我可以看看照片吗？",
            "当然可以，我把Apex Realty这套房源的媒体展示给您。",
        ),
    )

    require(
        "Chinese/English should fail",
        not agent_runtime._reply_script_compatible(
            "我可以看看照片吗？",
            "Sure, here are the available pictures.",
        ),
    )

    require(
        "Urdu-script reply with English brand should pass",
        agent_runtime._reply_script_compatible(
            "مجھے تصاویر دکھائیں",
            "جی بالکل، Apex Realty کی دستیاب تصاویر یہ ہیں۔",
        ),
    )

    require(
        "Urdu-script/English should fail",
        not agent_runtime._reply_script_compatible(
            "مجھے تصاویر دکھائیں",
            "Sure, here are the pictures.",
        ),
    )

    require(
        "Roman Urdu remains Latin-compatible",
        agent_runtime._reply_script_compatible(
            "is property ki pictures dikha dein",
            "Ji bilkul, available media neeche show ho raha hai.",
        ),
    )

    require(
        "French remains Latin-compatible",
        agent_runtime._reply_script_compatible(
            "Oui, je veux voir les médias.",
            "Bien sûr, les médias disponibles sont affichés ci-dessous.",
        ),
    )

    require(
        "logger must exist",
        agent_runtime.logger is not None,
    )

    print("")
    print("PASS")
    print(
        "Phase 2H-A13.6 mature language guard regression passed."
    )


if __name__ == "__main__":
    main()
