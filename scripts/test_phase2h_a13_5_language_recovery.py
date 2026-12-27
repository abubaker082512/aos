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
    require(
        "English/Chinese mismatch must be detected",
        not agent_runtime._reply_script_compatible(
            "hi",
            "你好！我是Apex Realty的AI助手。",
        ),
    )

    require(
        "English/English should pass",
        agent_runtime._reply_script_compatible(
            "hi",
            "Hi! Nice to meet you.",
        ),
    )

    require(
        "Chinese/Chinese should pass",
        agent_runtime._reply_script_compatible(
            "我可以看看照片吗？",
            "当然可以，我把这套房源的媒体展示给您。",
        ),
    )

    require(
        "Chinese/English should fail",
        not agent_runtime._reply_script_compatible(
            "我可以看看照片吗？",
            "Sure, here are the pictures.",
        ),
    )

    # Exercise the logger object that caused the HTTP 500.
    require(
        "module logger must exist",
        agent_runtime.logger is not None,
    )

    agent_runtime.logger.warning(
        "A13.5 logger path smoke test"
    )

    print("")
    print("PASS")
    print(
        "Phase 2H-A13.5 language recovery/logger guard passed."
    )


if __name__ == "__main__":
    main()
