from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from backend.brain.context import build_tenant_brain_context
from backend.brain.providers.base import AIProviderError
from backend.tenant.service import tenant_conn


PHASE = "2H-A9"
MATURITY_VERSION = "website-maturity-v1"

STAGE_QUALIFYING = "QUALIFYING"
STAGE_VALUE_PROVIDED = "VALUE_PROVIDED"
STAGE_MEDIA_SHARED = "MEDIA_SHARED"
STAGE_CONTACT_REQUESTED = "CONTACT_REQUESTED"
STAGE_LEAD_LINKED = "LEAD_LINKED"

FOLLOWUP_NONE = "NONE"
FOLLOWUP_DETAILS = "DETAILS"
FOLLOWUP_INTEREST = "INTEREST"
FOLLOWUP_VIEWING = "VIEWING"
FOLLOWUP_PROCEED = "PROCEED"
FOLLOWUP_REFINE = "REFINE"


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)

        return float(value)

    if isinstance(value, dict):
        return {
            str(k): _json_safe(v)
            for k, v in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [
            _json_safe(v)
            for v in value
        ]

    return value


def _system_state(
    state: dict[str, Any],
) -> dict[str, Any]:
    value = state.get("_system")

    return (
        dict(value)
        if isinstance(value, dict)
        else {}
    )


def set_stage(
    state: dict[str, Any],
    stage: str,
) -> dict[str, Any]:
    result = dict(state)

    system = _system_state(result)

    system["conversation_stage"] = stage

    result["_system"] = system

    return result


def last_property_ids(
    state: dict[str, Any],
) -> list[str]:
    system = _system_state(state)

    ids = system.get(
        "last_shown_property_ids"
    ) or []

    if not isinstance(ids, list):
        return []

    return [
        str(item)
        for item in ids
        if item
    ]


def _selection_index(
    message: str,
) -> int | None:
    text = str(message or "").lower()

    mapping = [
        (
            0,
            r"\b(first|1st|option\s*1|number\s*1)\b",
        ),
        (
            1,
            r"\b(second|2nd|option\s*2|number\s*2)\b",
        ),
        (
            2,
            r"\b(third|3rd|option\s*3|number\s*3)\b",
        ),
    ]

    for index, pattern in mapping:
        if re.search(pattern, text):
            return index

    if re.search(
        r"\b(this|that|it)\b",
        text,
    ):
        return 0

    return None


def _property_context(
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
) -> list[dict[str, Any]]:
    ids = last_property_ids(state)

    if not ids:
        return []

    selection = _selection_index(
        customer_message
    )

    if (
        selection is not None
        and selection < len(ids)
    ):
        ids = [ids[selection]]
    else:
        ids = ids[:3]

    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                reference_number,
                title,
                purpose,
                property_type,
                area,
                community,
                building,
                bedrooms,
                bathrooms,
                price,
                currency,
                size,
                size_unit,
                furnishing,
                status
            FROM properties
            WHERE id = ANY(%s::uuid[])
              AND status='ACTIVE'
            """,
            (ids,),
        ).fetchall()

    by_id = {
        str(row["id"]):
            _json_safe(dict(row))
        for row in rows
    }

    return [
        by_id[property_id]
        for property_id in ids
        if property_id in by_id
    ]


def _safe_json_object(
    raw: str,
) -> dict[str, Any]:
    text = str(raw or "").strip()

    if text.startswith("```"):
        text = re.sub(
            r"^```(?:json)?",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()

        text = re.sub(
            r"```$",
            "",
            text,
        ).strip()

    try:
        value = json.loads(text)

        return (
            value
            if isinstance(value, dict)
            else {}
        )

    except Exception:
        match = re.search(
            r"\{.*\}",
            text,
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
                if isinstance(value, dict)
                else {}
            )

        except Exception:
            return {}


def _clean_reply(value: Any) -> str:
    text = str(value or "").strip()

    text = re.sub(
        r"<think\b[^>]*>.*?</think>",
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


def _fallback_intent(
    message: str,
) -> str:
    text = str(message or "").strip().lower()

    if re.search(
        r"\b(book|schedule|arrange)\b.*\b(viewing|visit|tour)\b",
        text,
    ):
        return FOLLOWUP_VIEWING

    if re.search(
        r"\b(viewing|visit|tour)\b",
        text,
    ):
        return FOLLOWUP_VIEWING

    if re.search(
        r"\b(i want|go ahead|proceed|take it|interested in proceeding)\b",
        text,
    ):
        return FOLLOWUP_PROCEED

    if re.search(
        r"\b(interested|like this|like that|like the|looks good)\b",
        text,
    ):
        return FOLLOWUP_INTEREST

    if re.search(
        r"\b(more details|tell me more|details|more about)\b",
        text,
    ):
        return FOLLOWUP_DETAILS

    # Requirement-changing language should go back through normal
    # memory + inventory decision rather than being trapped here.
    if re.search(
        r"\b(change|instead|make it|actually|budget|bedroom|bedrooms|area|community|rent|buy|sale)\b",
        text,
    ):
        return FOLLOWUP_REFINE

    return FOLLOWUP_NONE


def classify_followup(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
) -> dict[str, Any]:
    properties = _property_context(
        tenant,
        state,
        customer_message,
    )

    if not properties:
        return {
            "intent": FOLLOWUP_NONE,
            "properties": [],
            "provider": None,
            "model": None,
            "source": "no_previous_property_context",
        }

    anonymous_user = {
        "id": None,
        "full_name": "Website Visitor",
        "role": "PUBLIC",
        "permissions": [],
    }

    prompt = f"""
You are the AgentOS conversation Brain.

This is an inbound Website Chat.
The customer has already received one or more grounded property options.

Customer message:
{customer_message}

Previously shown real property context:
{json.dumps(
    properties,
    ensure_ascii=False,
    default=str,
)}

Classify ONLY the customer's conversational intention.

Allowed intent values:
- DETAILS: wants more non-media information about an already shown property
- INTEREST: expresses interest/liking but has not asked to book/proceed
- VIEWING: wants to arrange/book/visit/view a property
- PROCEED: explicitly wants to proceed with an option
- REFINE: changes requirements so inventory should be searched again
- NONE: none of the above

Important:
- Media/photo/image/video/floorplan requests are handled by another tool,
  so classify those as NONE here.
- Do not invent an action.
- Do not classify a casual acknowledgement like "okay" as PROCEED.

Return ONLY JSON:
{{
  "intent": "DETAILS|INTEREST|VIEWING|PROCEED|REFINE|NONE"
}}
""".strip()

    try:
        context = build_tenant_brain_context(
            tenant,
            anonymous_user,
        )

        raw = context.provider.generate(
            prompt,
            structured=True,
            max_tokens=80,
            temperature=0,
        )

        parsed = _safe_json_object(raw)

        intent = str(
            parsed.get("intent")
            or ""
        ).strip().upper()

        allowed = {
            FOLLOWUP_DETAILS,
            FOLLOWUP_INTEREST,
            FOLLOWUP_VIEWING,
            FOLLOWUP_PROCEED,
            FOLLOWUP_REFINE,
            FOLLOWUP_NONE,
        }

        if intent not in allowed:
            intent = _fallback_intent(
                customer_message
            )

        return {
            "intent": intent,
            "properties": properties,
            "provider":
                context.provider.provider_name,
            "model":
                context.provider.model_name,
            "source": "ai_semantic_classifier",
        }

    except (
        AIProviderError,
        ValueError,
    ):
        return {
            "intent":
                _fallback_intent(
                    customer_message
                ),
            "properties": properties,
            "provider": None,
            "model": None,
            "source": "deterministic_fallback",
        }


def _fallback_followup_reply(
    intent: str,
    properties: list[dict[str, Any]],
) -> str:
    title = (
        str(
            properties[0].get("title")
            or "that property"
        )
        if properties
        else "that property"
    )

    if intent == FOLLOWUP_DETAILS:
        item = properties[0]

        facts = []

        if item.get("bedrooms") is not None:
            facts.append(
                f"{item['bedrooms']} bedrooms"
            )

        if item.get("bathrooms") is not None:
            facts.append(
                f"{item['bathrooms']} bathrooms"
            )

        if item.get("size"):
            facts.append(
                f"{item['size']} {item.get('size_unit') or ''}".strip()
            )

        if item.get("furnishing"):
            facts.append(
                str(item["furnishing"]).lower()
            )

        detail = ", ".join(facts)

        return (
            f"{title} is {detail}. "
            "What else would you like to know about it?"
            if detail
            else (
                f"I can help with more details about {title}. "
                "What would you like to know?"
            )
        )

    if intent == FOLLOWUP_INTEREST:
        return (
            f"Sure — {title} looks like the option you're interested in. "
            "Would you like me to help arrange a viewing?"
        )

    if intent in {
        FOLLOWUP_VIEWING,
        FOLLOWUP_PROCEED,
    }:
        return (
            "Absolutely. I can help move this forward. "
            "What's the best phone number to reach you on?"
        )

    return ""


def _followup_prompt(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    intent: str,
    properties: list[dict[str, Any]],
    contact_needed: bool,
) -> str:
    return f"""
You are the real customer-facing AgentOS AI assistant for:
{tenant.get('business_name')}

Channel:
Inbound Website Chat

Client behavioral model:
Understand → Context → Update → Decide → Act → Reply.

Customer message:
{customer_message}

Remembered state:
{json.dumps(
    state,
    ensure_ascii=False,
    default=str,
)}

Previously shown real properties:
{json.dumps(
    properties,
    ensure_ascii=False,
    default=str,
)}

Semantic follow-up intent:
{intent}

Contact is required now:
{str(contact_needed).lower()}

Write ONE concise, natural next response.

Rules:
- You are the conversational Brain, not a workflow script.
- Do not restart qualification.
- Ask only one logical next question.
- Do not show or mention images unless the customer explicitly asked for media.
- Do not invent property facts.
- If intent is DETAILS, answer from the real property data and ask one useful next question.
- If intent is INTEREST, acknowledge interest and naturally ask whether they want a viewing or another useful next step. Do not ask for phone yet.
- If intent is VIEWING or PROCEED and contact is required, ask naturally for ONE reliable phone number.
- Do not demand name/email/phone together.
- Do not expose tools, state, JSON or implementation details.
- Keep it short and human.

Return ONLY JSON:
{{
  "reply": "customer-facing reply"
}}
""".strip()


def generate_followup_reply(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    intent: str,
    properties: list[dict[str, Any]],
    contact_needed: bool,
) -> dict[str, Any]:
    fallback = _fallback_followup_reply(
        intent,
        properties,
    )

    anonymous_user = {
        "id": None,
        "full_name": "Website Visitor",
        "role": "PUBLIC",
        "permissions": [],
    }

    try:
        context = build_tenant_brain_context(
            tenant,
            anonymous_user,
        )

        raw = context.provider.generate(
            _followup_prompt(
                tenant=tenant,
                state=state,
                customer_message=
                    customer_message,
                intent=intent,
                properties=properties,
                contact_needed=
                    contact_needed,
            ),
            structured=True,
            max_tokens=150,
            temperature=0.35,
        )

        parsed = _safe_json_object(raw)

        reply = _clean_reply(
            parsed.get("reply")
            or ""
        )

        if reply:
            return {
                "reply": reply,
                "provider":
                    context.provider.provider_name,
                "model":
                    context.provider.model_name,
                "reply_source":
                    "ai_mature_followup",
            }

    except (
        AIProviderError,
        ValueError,
    ):
        pass

    return {
        "reply": fallback,
        "provider": None,
        "model": None,
        "reply_source":
            "deterministic_followup_fallback",
    }


def handle_post_search_followup(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    has_contact: bool,
) -> dict[str, Any] | None:
    if not last_property_ids(state):
        return None

    classified = classify_followup(
        tenant=tenant,
        state=state,
        customer_message=
            customer_message,
    )

    intent = classified["intent"]

    if intent in {
        FOLLOWUP_NONE,
        FOLLOWUP_REFINE,
    }:
        return None

    contact_needed = (
        intent in {
            FOLLOWUP_VIEWING,
            FOLLOWUP_PROCEED,
        }
        and not has_contact
    )

    reply_result = generate_followup_reply(
        tenant=tenant,
        state=state,
        customer_message=customer_message,
        intent=intent,
        properties=classified[
            "properties"
        ],
        contact_needed=contact_needed,
    )

    return {
        "intent": intent,
        "properties":
            classified["properties"],
        "contact_needed":
            contact_needed,
        "reply":
            reply_result["reply"],
        "provider":
            reply_result["provider"],
        "model":
            reply_result["model"],
        "reply_source":
            reply_result["reply_source"],
        "classifier_source":
            classified["source"],
        "version":
            MATURITY_VERSION,
    }
