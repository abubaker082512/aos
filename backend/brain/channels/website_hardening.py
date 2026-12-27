from __future__ import annotations

import re
from typing import Any


PHASE = "2H-A6"
HARDENING_VERSION = "website-hardening-v2"


BUSINESS_FIELDS = {
    "intent",
    "purpose",
    "area",
    "property_type",
    "bedrooms",
    "bathrooms",
    "budget_min",
    "budget_max",
    "furnishing",
}


def classify_control_turn(
    message: str,
) -> str:
    """
    Conversation-control classification only.

    This does NOT extract business facts and does NOT replace the AI
    understanding layer.

    It protects explicit flow-control phrases such as:
    - "okay continue"
    - "let's continue"
    - "go back to the property search"
    - "actually make it 3 bedrooms"
    """
    text = re.sub(
        r"\s+",
        " ",
        str(message or "").strip().lower(),
    )

    if not text:
        return "NORMAL"

    resume_patterns = [
        r"^(?:ok|okay|sure|yes|yeah)?\s*(?:please\s+)?continue[.!]?$",
        r"^(?:let'?s|lets)\s+continue[.!]?$",
        r"^(?:go|come)\s+back\s+to\s+(?:the\s+)?property\s+(?:search|discussion)[.!]?$",
        r"^(?:continue|resume)\s+(?:the\s+)?property\s+(?:search|discussion)[.!]?$",
        r"^(?:carry\s+on|go\s+on)[.!]?$",
    ]

    if any(
        re.search(
            pattern,
            text,
            flags=re.IGNORECASE,
        )
        for pattern in resume_patterns
    ):
        return "RESUME"

    correction_patterns = [
        r"\bactually\b",
        r"\binstead\b",
        r"\bchange\s+(?:it|that|my)\b",
        r"\bmake\s+it\b",
        r"\bcorrection\b",
        r"\bi\s+meant\b",
        r"\bnow\b",
    ]

    if any(
        re.search(
            pattern,
            text,
            flags=re.IGNORECASE,
        )
        for pattern in correction_patterns
    ):
        return "CORRECTION"

    return "NORMAL"


def _explicit_social_turn(
    message: str,
) -> bool:
    """
    Low-risk conversation-control guardrail.

    This does NOT interpret business requirements.
    It only catches obvious social/interruption messages so they
    never trigger inventory/search actions by accident.
    """
    text = re.sub(
        r"\s+",
        " ",
        str(message or "").strip().lower(),
    )

    social_patterns = [
        r"\bnot feeling well\b",
        r"\bfeeling unwell\b",
        r"\bfeeling sick\b",
        r"\bi(?:'m| am) sick\b",
        r"\bi(?:'m| am) tired\b",
        r"\bnot well today\b",
        r"^(?:thanks|thank you|thx)[.!]?$",
        r"^(?:hi|hello|hey)[.!]?$",
        r"^how are you[?!.]?$",
    ]

    return any(
        re.search(
            pattern,
            text,
            flags=re.IGNORECASE,
        )
        for pattern in social_patterns
    )


def effective_turn_type(
    *,
    message: str,
    ai_turn_type: str | None,
    state: dict[str, Any],
    state_updates: dict[str, Any] | None = None,
) -> tuple[str, str]:
    control = classify_control_turn(
        message
    )

    raw_turn_type = str(
        ai_turn_type or ""
    ).strip().lower()

    valid_turn_types = {
        "business",
        "social",
        "mixed",
    }

    turn_type = (
        raw_turn_type
        if raw_turn_type in valid_turn_types
        else "mixed"
    )

    updates = (
        state_updates
        if isinstance(
            state_updates,
            dict,
        )
        else {}
    )

    has_business_update = any(
        key in BUSINESS_FIELDS
        for key in updates
    )

    # Explicit corrections carrying business facts are business turns.
    if (
        control == "CORRECTION"
        and has_business_update
    ):
        return (
            "business",
            control,
        )

    # Explicit continue/resume restores the preserved business loop.
    if (
        control == "RESUME"
        and state.get(
            "intent"
        )
    ):
        return (
            "business",
            control,
        )

    # Obvious social interruption wins only when there is no new
    # business requirement in the same message.
    if (
        _explicit_social_turn(
            message
        )
        and not has_business_update
    ):
        return (
            "social",
            control,
        )

    # If AI returned an invalid literal such as
    # "business|social|mixed", it becomes mixed, never business.
    return (
        turn_type,
        control,
    )

def business_updates(
    updates: dict[str, Any] | None,
) -> dict[str, Any]:
    updates = (
        updates
        if isinstance(
            updates,
            dict,
        )
        else {}
    )

    return {
        key: value
        for key, value in updates.items()
        if key in BUSINESS_FIELDS
    }


def identity_was_updated(
    updates: dict[str, Any] | None,
) -> bool:
    updates = (
        updates
        if isinstance(
            updates,
            dict,
        )
        else {}
    )

    return any(
        key in updates
        for key in (
            "customer_phone",
            "customer_email",
        )
    )


def should_process_contact_identity(
    *,
    session: dict[str, Any],
    updates: dict[str, Any] | None,
    state: dict[str, Any],
) -> bool:
    """
    Prevent A5 contact-link logic from running on every later turn.

    Process identity when:
    1. phone/email was newly provided/corrected this turn, OR
    2. identity exists in state but the session has not been linked yet.
    """
    if identity_was_updated(
        updates
    ):
        return True

    if session.get(
        "linked_lead_id"
    ):
        return False

    return bool(
        state.get(
            "customer_phone"
        )
        or state.get(
            "customer_email"
        )
    )
