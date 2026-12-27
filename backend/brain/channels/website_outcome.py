from __future__ import annotations

import re
from typing import Any

from backend.tenant.service import tenant_conn


OUTCOME_VERSION = "website-outcome-v1"

CONTINUE = "CONTINUE"
HANDOFF_REQUESTED = "HANDOFF_REQUESTED"
ENDED = "ENDED"


def classify_outcome(message: str) -> str:
    text = re.sub(
        r"\s+",
        " ",
        str(message or "").strip().lower(),
    )

    if not text:
        return CONTINUE

    handoff_patterns = [
        r"\b(?:speak|talk|chat)\s+(?:to|with)\s+(?:a\s+)?(?:human|person|agent|representative|advisor)\b",
        r"\bconnect\s+me\s+(?:to|with)\s+(?:a\s+)?(?:human|person|agent|representative|advisor)\b",
        r"\bi\s+want\s+(?:a\s+)?(?:human|agent|representative|advisor)\b",
        r"\bcan\s+(?:someone|an?\s+agent|a\s+person)\s+(?:call|contact)\s+me\b",
        r"\bplease\s+(?:call|contact)\s+me\b",
    ]

    if any(re.search(p, text) for p in handoff_patterns):
        return HANDOFF_REQUESTED

    end_patterns = [
        r"^(?:bye|goodbye|bye bye)[.!]?$",
        r"^(?:that'?s all|thats all)[.!]?$",
        r"^(?:no thanks|no thank you)[.!]?$",
        r"^(?:nothing else|that will be all)[.!]?$",
        r"^(?:stop|end chat|end conversation)[.!]?$",
    ]

    if any(re.search(p, text) for p in end_patterns):
        return ENDED

    return CONTINUE


def outcome_reply(outcome: str) -> str | None:
    if outcome == HANDOFF_REQUESTED:
        return (
            "Of course. I've marked this conversation for human follow-up "
            "so a team member can continue with the context you've already shared."
        )

    if outcome == ENDED:
        return (
            "Thanks for chatting with us. Your conversation context is saved, "
            "and you can start a new conversation whenever you need help again."
        )

    return None


def persist_outcome(
    *,
    tenant: dict[str, Any],
    session_id: Any,
    outcome: str,
):
    with tenant_conn(tenant) as conn:
        if outcome == HANDOFF_REQUESTED:
            conn.execute(
                """
                UPDATE brain_sessions
                SET
                    outcome_status=%s,
                    handoff_requested_at=NOW(),
                    ended_at=NULL,
                    updated_at=NOW()
                WHERE id=%s
                """,
                (HANDOFF_REQUESTED, session_id),
            )

        elif outcome == ENDED:
            conn.execute(
                """
                UPDATE brain_sessions
                SET
                    outcome_status=%s,
                    ended_at=NOW(),
                    updated_at=NOW()
                WHERE id=%s
                """,
                (ENDED, session_id),
            )

        else:
            conn.execute(
                """
                UPDATE brain_sessions
                SET
                    outcome_status=%s,
                    updated_at=NOW()
                WHERE id=%s
                """,
                (CONTINUE, session_id),
            )
