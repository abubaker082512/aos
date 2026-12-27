"""Single platform-managed Guide shared by all AgentOS tenants.

Optional override: AGENTOS_SHARED_GUIDE_PATH. The file is read for each request,
so publishing a new approved version requires no Ollama retraining or app restart.
This module is not an access control boundary; all tools still enforce permissions.
"""
from __future__ import annotations

import os
from pathlib import Path

_DEFAULT_PATH = Path(__file__).resolve().parent / "knowledge" / "UNIFIED_AGENT_GUIDE.md"
_MAX_GUIDE_CHARS = 22000


def get_shared_guide() -> str:
    configured = os.getenv("AGENTOS_SHARED_GUIDE_PATH", "").strip()
    path = Path(configured).expanduser() if configured else _DEFAULT_PATH
    if not path.is_file():
        raise RuntimeError(f"AgentOS shared guide is missing: {path}")
    content = path.read_text(encoding="utf-8-sig").strip()
    if not content:
        raise RuntimeError("AgentOS shared guide must not be empty")
    if len(content) > _MAX_GUIDE_CHARS:
        raise RuntimeError("AgentOS shared guide exceeds configured 22,000-character limit")
    return content


def guide_prompt() -> str:
    return (
        "\n\nPLATFORM-PUBLISHED SHARED AGENT GUIDE (applies to all tenants; "
        "tenant identity, validated tools and security constraints take precedence):\n"
        + get_shared_guide()
        + "\nEND SHARED AGENT GUIDE\n"
    )
