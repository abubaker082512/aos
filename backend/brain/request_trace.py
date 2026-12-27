"""Console trace for live AgentOS Brain. No raw messages, phone numbers or secrets."""
from __future__ import annotations
import logging
import os
import sys
import time
from uuid import uuid4

_LOGGER = logging.getLogger("agentos.brain.flow")
if not _LOGGER.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
    _LOGGER.addHandler(handler)
_LOGGER.setLevel(logging.INFO)
_LOGGER.propagate = False

def new_trace():
    return uuid4().hex[:12], time.perf_counter()

def trace(rid: str, step: str, **safe_fields):
    if os.getenv("AGENTOS_BRAIN_TRACE", "true").lower() in ("0", "false", "off"):
        return
    allowed = {"tenant", "guide_chars", "history_count", "stage", "provider", "model",
               "scope", "action", "success", "duration_ms", "tool_found", "memory_keys",
               "status", "reason_code"}
    details = " ".join(f"{k}={str(v)[:80]}" for k, v in safe_fields.items() if k in allowed)
    _LOGGER.info("[BRAIN:%s] %-18s %s", rid, step, details)
