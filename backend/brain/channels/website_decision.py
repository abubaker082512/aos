from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from backend.brain.context import build_tenant_brain_context
from backend.brain.providers.base import AIProviderError


PHASE = "2H-A3"
DECISION_VERSION = "website-decision-v2"


@dataclass(frozen=True)
class Decision:
    next_action: str
    missing_fields: list[str]
    question_field: str | None
    question: str | None
    reason: str
    ready_for_inventory: bool


# Stable qualification policy.
#
# The model does NOT decide which tenant DB field is mandatory.
# Business rules stay deterministic and provider-neutral.
#
# For the current Real Estate website flow:
# - intent is normally captured automatically from customer language.
# - purpose is the most important missing field after property intent.
# - area / property_type / bedrooms / budget improve inventory relevance.
# - inventory search is allowed when enough useful criteria exist.
#
# We do not require every possible field before providing value.
REAL_ESTATE_PRIORITY = [
    "purpose",
    "area",
    "property_type",
    "bedrooms",
    "budget_max",
]


def _has_value(
    state: dict[str, Any],
    field: str,
) -> bool:
    value = state.get(field)

    if value is None:
        return False

    if isinstance(value, str):
        return bool(value.strip())

    return True


def _missing_real_estate_fields(
    state: dict[str, Any],
) -> list[str]:
    return [
        field
        for field in REAL_ESTATE_PRIORITY
        if not _has_value(state, field)
    ]


def _is_inventory_ready(
    state: dict[str, Any],
) -> bool:
    """
    Client-friendly readiness rule.

    We want to provide value without interrogating the customer.

    Minimum useful search:
    - property search intent
    - purpose
    - location OR property type
    - plus at least one useful qualifier such as bedrooms or budget

    The exact property search service remains deterministic in A4.
    """
    if state.get("intent") != "property_search":
        return False

    if not _has_value(state, "purpose"):
        return False

    has_location_or_type = (
        _has_value(state, "area")
        or _has_value(state, "property_type")
    )

    has_qualifier = any(
        _has_value(state, field)
        for field in (
            "bedrooms",
            "budget_min",
            "budget_max",
            "bathrooms",
            "furnishing",
        )
    )

    return (
        has_location_or_type
        and has_qualifier
    )


def decide_next_step(
    *,
    state: dict[str, Any],
    turn_type: str | None,
) -> Decision:
    """
    Decide the next website-chat action without calling an LLM.

    This makes behavior consistent when a tenant changes
    Ollama -> GPT -> Gemini -> Anthropic.
    """

    normalized_turn_type = str(
        turn_type or "mixed"
    ).strip().lower()

    # Social turns should not erase or restart business context.
    # A later phase can enrich general social response behavior.
    if normalized_turn_type == "social":
        return Decision(
            next_action="SOCIAL_REPLY",
            missing_fields=[],
            question_field=None,
            question=None,
            reason="Current turn is social; preserve business state.",
            ready_for_inventory=False,
        )

    if state.get("intent") != "property_search":
        return Decision(
            next_action="ASK_QUESTION",
            missing_fields=["intent"],
            question_field="intent",
            question=None,
            reason="Customer business objective is not clear yet.",
            ready_for_inventory=False,
        )

    missing = _missing_real_estate_fields(
        state
    )

    if _is_inventory_ready(state):
        return Decision(
            next_action="SEARCH_INVENTORY",
            missing_fields=missing,
            question_field=None,
            question=None,
            reason=(
                "Enough property criteria exist to provide value "
                "through inventory search."
            ),
            ready_for_inventory=True,
        )

    question_field = (
        missing[0]
        if missing
        else None
    )

    return Decision(
        next_action="ASK_QUESTION",
        missing_fields=missing,
        question_field=question_field,
        question=None,
        reason=(
            f"Need one useful qualification field: {question_field}."
            if question_field
            else "Need one additional useful qualification detail."
        ),
        ready_for_inventory=False,
    )


def _safe_text(
    value: str,
) -> str:
    text = str(
        value or ""
    ).strip()

    # Never allow model think-tags into customer output.
    text = re.sub(
        r"<think\b[^>]*>.*?</think>",
        "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    ).strip()

    if re.search(
        r"</think\s*>",
        text,
        flags=re.IGNORECASE,
    ):
        text = re.split(
            r"</think\s*>",
            text,
            flags=re.IGNORECASE,
        )[-1].strip()

    text = re.sub(
        r"</?think\b[^>]*>",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()

    # Remove accidental wrapping quotes.
    if (
        len(text) >= 2
        and text[0] == text[-1]
        and text[0] in {"'", '"'}
    ):
        text = text[1:-1].strip()

    return text



def _safe_json_object(
    text: str,
) -> dict[str, Any]:
    raw = str(
        text or ""
    ).strip()

    if raw.startswith("```"):
        raw = re.sub(
            r"^```(?:json)?",
            "",
            raw,
            flags=re.IGNORECASE,
        ).strip()

        raw = re.sub(
            r"```$",
            "",
            raw,
        ).strip()

    try:
        value = json.loads(
            raw
        )

        return (
            value
            if isinstance(
                value,
                dict,
            )
            else {}
        )

    except Exception:
        match = re.search(
            r"\{.*\}",
            raw,
            flags=re.DOTALL,
        )

        if not match:
            return {}

        try:
            value = json.loads(
                match.group(0)
            )

            return (
                value
                if isinstance(
                    value,
                    dict,
                )
                else {}
            )

        except Exception:
            return {}


def _looks_like_internal_reasoning(
    text: str,
) -> bool:
    low = str(
        text or ""
    ).strip().lower()

    if not low:
        return True

    leak_markers = [
        "we are given",
        "we must",
        "the brain has already decided",
        "current remembered customer state",
        "latest customer message",
        "rules:",
        "steps:",
        "natural response idea",
        "actual tool result",
        "the problem states",
        "we need the field",
        "return only",
        "customer-facing response that asks",
    ]

    if any(
        marker in low
        for marker in leak_markers
    ):
        return True

    # Customer replies should not be huge prompt echoes.
    if len(
        text
    ) > 500:
        return True

    return False


def _extract_reply_json(
    raw: str,
) -> str:
    payload = _safe_json_object(
        raw
    )

    reply = _safe_text(
        payload.get(
            "reply"
        )
        or ""
    )

    if _looks_like_internal_reasoning(
        reply
    ):
        return ""

    return reply

def _fallback_question(
    field: str | None,
) -> str:
    questions = {
        "intent":
            "How can I help you today—are you looking for a property?",

        "purpose":
            "Are you looking to rent or buy?",

        "area":
            "Which area would you prefer?",

        "property_type":
            "What type of property are you looking for?",

        "bedrooms":
            "How many bedrooms would you prefer?",

        "budget_max":
            "What budget range would you like me to work with?",
    }

    return questions.get(
        field,
        "What would be the most important requirement for you?",
    )


def _question_prompt(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    question_field: str,
    customer_message: str,
) -> str:
    return f"""
You are the customer-facing conversation writer for AgentOS.

Business:
{tenant.get('business_name')}

Channel:
Inbound Website Chat

The Brain has ALREADY decided the next business step.
Do not change that decision.

Current remembered customer state:
{json.dumps(
    state,
    ensure_ascii=False,
    default=str,
)}

Latest customer message:
{customer_message}

The ONE field we need next:
{question_field}

Write ONE short, natural customer-facing response that asks only for
that field.

Rules:
- Sound warm and human, not like a form.
- Ask only ONE logical question.
- Do not ask for name, phone or email.
- Do not restart qualification.
- Do not repeat questions whose answer is already in state.
- Do not mention internal fields, JSON, state, tools or databases.
- Do not claim you searched inventory.
- Do not invent property listings.
- Do not claim you have found a property.
- Keep it concise.
- No bullet list.
- No markdown.
- No reasoning.
- No <think> tags.

Examples:

Need purpose:
"Of course. Are you looking to rent or buy?"

Need bedrooms:
"Sure. How many bedrooms would you prefer?"

Need budget_max:
"What budget range would you like me to work with?"

Return ONLY valid JSON in this exact shape:

{{
  "reply": "customer-facing sentence"
}}
""".strip()


def _social_prompt(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
) -> str:
    return f"""
You are the customer-facing AgentOS assistant for:
{tenant.get('business_name')}

The latest customer message is social rather than a new business
requirement.

Existing business context must remain preserved:
{json.dumps(
    state,
    ensure_ascii=False,
    default=str,
)}

Customer:
{customer_message}

Reply naturally and briefly.

Rules:
- Do not erase or restart the existing business conversation.
- Do not force a qualification question into a clearly social moment.
- Do not claim feelings, consciousness or a physical body.
- Do not invent inventory.
- No internal reasoning.
- No <think> tags.
- No markdown.

Return ONLY valid JSON in this exact shape:

{{
  "reply": "customer-facing reply"
}}
""".strip()


def generate_reply_for_decision(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    decision: Decision,
) -> dict[str, Any]:
    """
    AI is used for language, not business-policy selection.
    """

    if decision.next_action == "SEARCH_INVENTORY":
        return {
            "reply": None,
            "provider": None,
            "model": None,
            "reply_source": "action_pending",
        }

    anonymous_user = {
        "id": None,
        "full_name": "Website Visitor",
        "role": "PUBLIC",
        "permissions": [],
    }

    context = build_tenant_brain_context(
        tenant,
        anonymous_user,
    )

    if decision.next_action == "SOCIAL_REPLY":
        prompt = _social_prompt(
            tenant=tenant,
            state=state,
            customer_message=customer_message,
        )

        fallback = (
            "Of course. Take care, and we can continue whenever you're ready."
        )

    else:
        field = (
            decision.question_field
            or "intent"
        )

        prompt = _question_prompt(
            tenant=tenant,
            state=state,
            question_field=field,
            customer_message=customer_message,
        )

        fallback = _fallback_question(
            field
        )

    reply_source = "ai_structured"

    try:
        raw = context.provider.generate(
            prompt,
            structured=True,
            max_tokens=100,
            temperature=0.2,
        )

        reply = _extract_reply_json(
            raw
        )

        if not reply:
            reply = fallback
            reply_source = (
                "deterministic_fallback"
            )

    except AIProviderError:
        reply = fallback
        reply_source = (
            "deterministic_fallback"
        )

    reply = " ".join(
        part.strip()
        for part in reply.splitlines()
        if part.strip()
    ).strip()

    return {
        "reply": reply,
        "provider":
            context.provider.provider_name,
        "model":
            context.provider.model_name,
        "reply_source":
            reply_source,
    }


def evaluate_and_reply(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    turn_type: str | None,
    customer_message: str,
) -> dict[str, Any]:

    decision = decide_next_step(
        state=state,
        turn_type=turn_type,
    )

    generated = generate_reply_for_decision(
        tenant=tenant,
        state=state,
        customer_message=customer_message,
        decision=decision,
    )

    return {
        "next_action":
            decision.next_action,

        "missing_fields":
            decision.missing_fields,

        "question_field":
            decision.question_field,

        "question":
            generated["reply"],

        "reason":
            decision.reason,

        "ready_for_inventory":
            decision.ready_for_inventory,

        "provider":
            generated["provider"],

        "model":
            generated["model"],

        "reply_source":
            generated["reply_source"],

        "decision_version":
            DECISION_VERSION,
    }
