from __future__ import annotations

import json
import os
import re
import logging
import time
from difflib import SequenceMatcher
from datetime import date, datetime
from uuid import UUID
from decimal import Decimal
from typing import Any

from backend.brain.shared_guide import guide_prompt, get_shared_guide
from backend.brain.request_trace import new_trace, trace
from backend.brain.context import build_tenant_brain_context
from backend.brain.understanding import (
    explicit_bedrooms_from_text as _explicit_bedrooms_from_text,
    normalize_real_estate_terms as _normalize_real_estate_terms,
    REAL_ESTATE_WORDS,
)
from backend.brain.providers.base import AIProviderError
from backend.brain import agent_weather
from backend.brain.channels import website_contact
from backend.brain.channels import website_inventory
from backend.brain.channels import website_media
from backend.brain.channels import website_location
from backend.brain.channels import website_closing
from backend.brain.channels import website_handoff
from backend.tenant.service import tenant_conn


PHASE = "2H-A11"
RUNTIME_VERSION = "brain-first-runtime-v1.10-contextual-budget-professional-replies"

SCOPE_BUSINESS = "BUSINESS"
SCOPE_GENERAL_CONVERSATION = "GENERAL_CONVERSATION"
SCOPE_GENERAL_UTILITY = "GENERAL_UTILITY"
SCOPE_OUT_OF_SCOPE = "OUT_OF_SCOPE"

ACTION_NONE = "NONE"
ACTION_SEARCH = "SEARCH_PROPERTIES"
ACTION_DETAILS = "GET_PROPERTY_DETAILS"
ACTION_MEDIA = "GET_PROPERTY_MEDIA"
ACTION_LOCATION = "GET_PROPERTY_LOCATION"
ACTION_WEATHER = "WEATHER"
ACTION_LEAD = "CREATE_OR_LINK_LEAD"
ACTION_HANDOFF = "HANDOFF"
ACTION_END = "END"

ALLOWED_ACTIONS = {
    ACTION_NONE,
    ACTION_SEARCH,
    ACTION_DETAILS,
    ACTION_MEDIA,
    ACTION_LOCATION,
    ACTION_WEATHER,
    ACTION_LEAD,
    ACTION_HANDOFF,
    ACTION_END,
}

MEMORY_FIELDS = {
    "customer_name",
    "customer_phone",
    "customer_email",
    "intent",
    "purpose",
    "area",
    "community",
    "building",
    "property_type",
    "bedrooms",
    "bathrooms",
    "budget_min",
    "budget_max",
    "furnishing",
}

REAL_ESTATE_FIELDS = {
    "intent",
    "purpose",
    "area",
    "community",
    "building",
    "property_type",
    "bedrooms",
    "bathrooms",
    "budget_min",
    "budget_max",
    "furnishing",
}


class BrainRuntimeError(RuntimeError):
    pass


def _json_safe(
    value: Any,
) -> Any:
    """
    Recursively convert PostgreSQL/Python values to JSON primitives.
    """
    if isinstance(
        value,
        Decimal,
    ):
        if value == value.to_integral_value():
            return int(value)

        return float(value)

    if isinstance(
        value,
        UUID,
    ):
        return str(value)

    if isinstance(
        value,
        (datetime, date),
    ):
        return value.isoformat()

    if isinstance(
        value,
        dict,
    ):
        return {
            str(key):
                _json_safe(item)
            for key, item
            in value.items()
        }

    if isinstance(
        value,
        (list, tuple, set),
    ):
        return [
            _json_safe(item)
            for item in value
        ]

    return value



def _safe_json_object(
    raw: str,
) -> dict[str, Any]:
    text = str(
        raw or ""
    ).strip()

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
            if isinstance(
                value,
                dict,
            )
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
                if isinstance(
                    value,
                    dict,
                )
                else {}
            )

        except Exception:
            return {}


def _clean_reply(
    value: Any,
) -> str:
    text = str(
        value or ""
    ).strip()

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


def _looks_like_internal_reply(value: str) -> bool:
    text = str(value or "").strip().lower()
    if not text or len(text) > 300:
        return True
    markers = (
        "let me think",
        "let me figure",
        "the user",
        "customer message:",
        "assistant's previous response",
        "we need to",
        "we are given",
        "i need to",
        "i should",
        "the task is",
        "the prompt",
        "chain of thought",
        "step by step",
        "analysis:",
        "as an ai",
    )
    return any(marker in text for marker in markers)


def _anonymous_user() -> dict[str, Any]:
    return {
        "id": None,
        "full_name":
            "Website Visitor",
        "role": "PUBLIC",
        "permissions": [],
    }



def _ai_first_conversation_enabled() -> bool:
    """Use the configured provider for conversation decisions, not scripted shortcuts.

    Business actions, authentication, tenant boundaries, CRM writes and viewing
    status remain server-validated. Set AGENTOS_AI_FIRST_CONVERSATION=false to
    return to the legacy shortcut behavior for diagnosis.
    """
    return str(os.getenv("AGENTOS_AI_FIRST_CONVERSATION", "true")).strip().lower() not in {
        "0", "false", "off", "no",
    }


def _ai_narration_enabled() -> bool:
    """AI chooses customer-facing prose; tool data remains server authoritative."""
    return _ai_first_conversation_enabled() and str(
        os.getenv("AGENTOS_AI_TOOL_REPLIES", "true")
    ).strip().lower() not in {"0", "false", "off", "no"}


def _fast_local_setting() -> str:
    return str(
        os.getenv(
            "AGENTOS_FAST_LOCAL_TEST",
            "auto",
        )
        or "auto"
    ).strip().lower()


def _fast_local_enabled_for_context(
    context: Any,
) -> bool:
    setting = _fast_local_setting()

    if setting in {
        "0",
        "false",
        "off",
        "no",
    }:
        return False

    provider = str(
        getattr(
            context.provider,
            "provider_name",
            ""
        )
        or ""
    ).strip().lower()

    model = str(
        getattr(
            context.provider,
            "model_name",
            ""
        )
        or ""
    ).strip().lower()

    if setting in {
        "1",
        "true",
        "on",
        "yes",
    }:
        return provider == "ollama"

    return (
        provider == "ollama"
        and model.startswith(
            "qwen3"
        )
    )


def _fast_local_enabled_for_plan(
    plan: dict[str, Any],
) -> bool:
    setting = _fast_local_setting()

    if setting in {
        "0",
        "false",
        "off",
        "no",
    }:
        return False

    provider = str(
        plan.get(
            "provider"
        )
        or ""
    ).strip().lower()

    model = str(
        plan.get(
            "model"
        )
        or ""
    ).strip().lower()

    if setting in {
        "1",
        "true",
        "on",
        "yes",
    }:
        return provider == "ollama"

    return (
        provider == "ollama"
        and model.startswith(
            "qwen3"
        )
    )



def _history_for_prompt(
    history: list[dict[str, Any]],
) -> list[dict[str, str]]:
    result = []

    history_limit = (
        8
        if _fast_local_setting()
        not in {
            "0",
            "false",
            "off",
            "no",
        }
        else 14
    )

    for item in (
        history or []
    )[-history_limit:]:
        role = str(
            item.get(
                "role"
            )
            or ""
        ).upper()

        if role not in {
            "CUSTOMER",
            "ASSISTANT",
        }:
            continue

        result.append({
            "role":
                role,

            "content":
                str(
                    item.get(
                        "content"
                    )
                    or ""
                ),
        })

    return result


def _normalize_phone(
    value: Any,
) -> str | None:
    text = str(
        value or ""
    ).strip()

    if not text:
        return None

    try:
        return (
            website_contact
            .normalize_phone(
                text
            )
        )
    except Exception:
        return text


def _normalize_email(
    value: Any,
) -> str | None:
    text = str(
        value or ""
    ).strip()

    if not text:
        return None

    try:
        return (
            website_contact
            .normalize_email(
                text
            )
        )
    except Exception:
        return text.lower()


def _normalize_memory_set(
    values: Any,
) -> dict[str, Any]:
    if not isinstance(
        values,
        dict,
    ):
        return {}

    result = {}

    for key, value in values.items():
        field = str(
            key or ""
        ).strip()

        if field not in MEMORY_FIELDS:
            continue

        if value in (
            None,
            "",
        ):
            continue

        if field in {
            "bedrooms",
            "bathrooms",
        }:
            try:
                result[field] = int(
                    float(
                        value
                    )
                )
            except Exception:
                continue

        elif field in {
            "budget_min",
            "budget_max",
        }:
            try:
                result[field] = float(
                    value
                )
            except Exception:
                continue

        elif field == "purpose":
            purpose = str(
                value
            ).strip().upper()

            if purpose in {
                "RENT",
                "SALE",
            }:
                result[field] = purpose

        elif field == "customer_phone":
            normalized = _normalize_phone(
                value
            )

            if normalized:
                result[field] = normalized

        elif field == "customer_email":
            normalized = _normalize_email(
                value
            )

            if normalized:
                result[field] = normalized

        else:
            result[field] = str(
                value
            ).strip()

    return result


def _normalize_clear(
    values: Any,
) -> list[str]:
    if not isinstance(
        values,
        list,
    ):
        return []

    result = []

    for item in values:
        field = str(
            item or ""
        ).strip()

        if (
            field in MEMORY_FIELDS
            and field not in result
        ):
            result.append(
                field
            )

    return result


def apply_memory_plan(
    current_state: dict[str, Any],
    memory_set: dict[str, Any],
    memory_clear: list[str],
) -> dict[str, Any]:
    state = dict(
        current_state or {}
    )

    for field in memory_clear:
        state.pop(
            field,
            None,
        )

    safe_set = dict(memory_set or {})
    area = safe_set.get("area")
    if isinstance(area, str) and (re.fullmatch(r"[+\d\s()-]{7,}", area.strip()) or re.search(r"\b\d{8,}\b", area)):
        safe_set.pop("area", None)
    # Never allow a phone captured during viewing to be mistaken for a location.
    state.update(safe_set)

    return state


def _system_state(
    state: dict[str, Any],
) -> dict[str, Any]:
    value = state.get(
        "_system"
    )

    return (
        dict(value)
        if isinstance(
            value,
            dict,
        )
        else {}
    )


def _last_property_context(
    tenant: dict[str, Any],
    state: dict[str, Any],
) -> list[dict[str, Any]]:
    system = _system_state(
        state
    )

    ids = (
        system.get(
            "last_shown_property_ids"
        )
        or []
    )

    if not isinstance(
        ids,
        list,
    ):
        return []

    ids = [
        str(item)
        for item in ids
        if item
    ][:5]

    if not ids:
        return []

    with tenant_conn(
        tenant
    ) as conn:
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
                status,
                latitude,
                longitude
            FROM properties
            WHERE id = ANY(%s::uuid[])
            """,
            (
                ids,
            ),
        ).fetchall()

    by_id = {
        str(row["id"]):
            _json_safe(
                dict(row)
            )
        for row in rows
    }

    return [
        by_id[item]
        for item in ids
        if item in by_id
    ]



REQUIRED_SEARCH_FIELDS = (
    "purpose",
    "area",
    "bedrooms",
    "budget_max",
)


def _numbered_property_context(
    property_context: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        {
            "index": index + 1,
            **dict(item),
        }
        for index, item in enumerate(
            property_context
            or []
        )
    ]


def _missing_search_fields(state: dict[str, Any]) -> list[str]:
    """Return required Website search fields in the order we should ask for them."""
    missing = []
    if str(state.get("purpose") or "").upper() not in {"RENT", "SALE"}:
        missing.append("purpose")
    if not str(state.get("area") or "").strip():
        missing.append("area")
    bedrooms = state.get("bedrooms")
    if bedrooms in (None, ""):
        missing.append("bedrooms")
    else:
        try:
            bedroom_count = float(bedrooms)
            if bedroom_count < 0 or not bedroom_count.is_integer():
                missing.append("bedrooms")
        except (TypeError, ValueError):
            missing.append("bedrooms")
    budget_max = state.get("budget_max")
    if budget_max in (None, ""):
        missing.append("budget_max")
    else:
        try:
            if float(budget_max) <= 0:
                missing.append("budget_max")
        except (TypeError, ValueError):
            missing.append("budget_max")
    return missing


def _parse_human_number(
    value: str,
) -> float | None:
    text = str(
        value
        or ""
    ).strip().lower()

    if not text:
        return None

    # This parser is used only for short contextual answers such as:
    # 3, 180000, 180k, AED 180,000, 1.5m.
    if len(text) > 40:
        return None

    match = re.search(
        r"(?:aed|dhs?|dirhams?)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*([km])?",
        text,
        flags=re.IGNORECASE,
    )

    if not match:
        return None

    try:
        number = float(
            match.group(1).replace(
                ",",
                "",
            )
        )
    except ValueError:
        return None

    suffix = str(
        match.group(2)
        or ""
    ).lower()

    if suffix == "k":
        number *= 1000
    elif suffix == "m":
        number *= 1000000

    return number


def _bind_short_answer_from_context(
    *,
    plan: dict[str, Any],
    current_state: dict[str, Any],
    customer_message: str,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Reliability guard for short numeric answers.

    The Brain remains responsible for intent. This only binds an unambiguous
    numeric reply to the field the Brain asked for on the immediately previous
    turn, so answers such as `3` or `180k` are not lost.
    """
    result = dict(
        plan
    )

    system = _system_state(
        current_state
    )

    last_question_field = str(
        system.get(
            "last_question_field"
        )
        or ""
    )

    # The planner can phrase a qualification question correctly while omitting
    # its machine-readable field. Recover the field from the last assistant
    # turn so a short answer such as "135k" is not discarded.
    if last_question_field not in {"bedrooms", "budget_max"}:
        last_assistant_message = next(
            (
                str(item.get("content") or "").strip().lower()
                for item in reversed(history or [])
                if str(item.get("role") or "").upper() == "ASSISTANT"
            ),
            "",
        )
        if re.search(r"\b(budget|monthly|annually|annual|yearly|per year|per month)\b", last_assistant_message):
            last_question_field = "budget_max"
        elif re.search(r"\b(bedroom|bedrooms|bhk|beds?)\b", last_assistant_message):
            last_question_field = "bedrooms"

    if last_question_field not in {
        "bedrooms",
        "budget_max",
    }:
        return result

    memory_set = dict(
        result.get(
            "memory_set"
        )
        or {}
    )

    if memory_set.get(
        last_question_field
    ) not in (
        None,
        "",
    ):
        return result

    parsed = _parse_human_number(
        customer_message
    )

    if parsed is None:
        return result

    if last_question_field == "bedrooms":
        if (
            parsed < 0
            or parsed > 20
            or not float(
                parsed
            ).is_integer()
        ):
            return result

        memory_set[
            "bedrooms"
        ] = int(
            parsed
        )

    elif last_question_field == "budget_max":
        if parsed <= 0:
            return result

        # Rental inventory prices are annual. If an earlier assistant turn
        # explicitly requested a monthly amount, normalize that answer to its
        # annual equivalent before it is used as the database price ceiling.
        previous_budget_question = next(
            (
                str(item.get("content") or "").strip().lower()
                for item in reversed(history or [])
                if str(item.get("role") or "").upper() == "ASSISTANT"
                and re.search(r"\b(budget|monthly|annually|annual|yearly|per year|per month)\b", str(item.get("content") or "").lower())
            ),
            "",
        )
        if (
            str(current_state.get("purpose") or "").upper() == "RENT"
            and re.search(r"\b(monthly|per month)\b", previous_budget_question)
            and not re.search(r"\b(annual|annually|yearly|per year)\b", previous_budget_question)
        ):
            parsed *= 12

        memory_set[
            "budget_max"
        ] = float(
            parsed
        )

    result[
        "memory_set"
    ] = memory_set

    result["_bound_short_answer_field"] = last_question_field

    return result


def _normalize_selection_mode(
    value: Any,
) -> str | None:
    text = str(
        value
        or ""
    ).strip().upper()

    if text in {
        "ALL",
        "ONE",
    }:
        return text

    return None


def _normalize_property_index(
    value: Any,
) -> int | None:
    if value in (
        None,
        "",
    ):
        return None

    try:
        index = int(
            value
        )
    except (
        TypeError,
        ValueError,
    ):
        return None

    return (
        index
        if index >= 1
        else None
    )



def _adjacent_property_index(
    context: list[dict[str, Any]],
    focused_property_id: str | None,
    direction: str,
) -> int | None:
    focused = str(
        focused_property_id
        or ""
    ).strip()

    if not focused:
        return None

    current_index = None

    for index, item in enumerate(
        context,
        start=1,
    ):
        if str(
            item.get(
                "id"
            )
        ) == focused:
            current_index = index
            break

    if current_index is None:
        return None

    if direction == "NEXT":
        candidate = current_index + 1

    elif direction == "PREVIOUS":
        candidate = current_index - 1

    else:
        return None

    if (
        candidate < 1
        or candidate > len(
            context
        )
    ):
        return None

    return candidate




def _ordinal_property_index_from_text(
    customer_message: str,
) -> int | None:
    """Resolve explicit ordinal references against already-numbered results."""
    text = str(
        customer_message
        or ""
    ).strip().lower()

    if not text:
        return None

    ordinals = {
        "first": 1,
        "1st": 1,
        "second": 2,
        "2nd": 2,
        "third": 3,
        "3rd": 3,
        "fourth": 4,
        "4th": 4,
        "fifth": 5,
        "5th": 5,
        "sixth": 6,
        "6th": 6,
        "seventh": 7,
        "7th": 7,
        "eighth": 8,
        "8th": 8,
        "ninth": 9,
        "9th": 9,
        "tenth": 10,
        "10th": 10,
    }

    for token, index in ordinals.items():
        if re.search(
            rf"\b{re.escape(token)}\b",
            text,
        ):
            return index

    match = re.search(
        r"\b(?:property|option|listing|number|no\.?)\s*#?\s*([1-9][0-9]?)\b",
        text,
        flags=re.IGNORECASE,
    )

    if match:
        try:
            return int(
                match.group(1)
            )
        except ValueError:
            return None

    # "show 3", "the 2 one", "option #4" style only when a property noun is
    # present elsewhere, avoiding accidental interpretation of prices/bedrooms.
    if re.search(
        r"\b(?:property|option|listing|one)\b",
        text,
    ):
        match = re.search(
            r"\b([1-9][0-9]?)\b",
            text,
        )

        if match:
            try:
                return int(
                    match.group(1)
                )
            except ValueError:
                return None

    return None



def _resolve_grounded_property_reference(
    *,
    plan: dict[str, Any],
    customer_message: str,
    current_state: dict[str, Any],
    property_context: list[dict[str, Any]],
) -> dict[str, Any]:
    """Bind explicit ordinal/relative references to the grounded result list."""
    result = dict(plan)
    arguments = dict(result.get("action_arguments") or {})

    if (
        arguments.get("property_id")
        or arguments.get("reference_number")
        or arguments.get("property_index")
        or arguments.get("selection") == "ALL"
    ):
        return result

    if not property_context:
        return result

    ordinal = _ordinal_property_index_from_text(customer_message)
    if ordinal is not None and ordinal <= len(property_context):
        arguments["property_index"] = ordinal
        result["action_arguments"] = arguments
        return result

    text = str(customer_message or "").lower()
    direction = None
    if re.search(r"\bnext(?:\s+one|\s+property|\s+option)?\b", text):
        direction = "NEXT"
    elif (
        re.search(r"\bprevious(?:\s+one|\s+property|\s+option)?\b", text)
        or re.search(r"\bprior(?:\s+one|\s+property|\s+option)?\b", text)
    ):
        direction = "PREVIOUS"

    if direction:
        focused = str(_system_state(current_state).get("focused_property_id") or "")
        index = _adjacent_property_index(property_context, focused, direction)
        if index is not None:
            arguments["property_index"] = index
            arguments["selection_direction"] = direction
            result["action_arguments"] = arguments
            return result

    if len(property_context) == 1:
        arguments["property_index"] = 1
        result["action_arguments"] = arguments

    return result


def _needs_property_selection(
    *,
    plan: dict[str, Any],
    property_context: list[dict[str, Any]],
) -> bool:
    if len(property_context) <= 1:
        return False
    if plan.get("action_name") not in {ACTION_DETAILS, ACTION_MEDIA, ACTION_LOCATION}:
        return False
    arguments = plan.get("action_arguments") or {}
    return not bool(
        arguments.get("property_id")
        or arguments.get("reference_number")
        or arguments.get("property_index")
        or arguments.get("selection") == "ALL"
    )


def _multi_property_reasoning_prompt(
    *,
    customer_message: str,
    property_context: list[dict[str, Any]],
    focused_property_id: str | None,
) -> str:
    numbered = _numbered_property_context(
        property_context
    )

    return f"""
You are reasoning ONLY over real properties already shown by AgentOS.

LATEST CUSTOMER MESSAGE:
{customer_message}

FOCUSED PROPERTY ID:
{focused_property_id or "none"}

NUMBERED GROUNDED PROPERTIES:
{json.dumps(
    numbered,
    ensure_ascii=False,
    default=str,
)}

Understand which shown property/properties the customer means.

You may reason from grounded attributes such as:
price, bedrooms, bathrooms, furnishing, size, building, community, area,
reference number, and the numbered order already shown.

Examples:
- "which one is cheaper?" -> DETAILS + ALL
- "compare all three" -> DETAILS + ALL
- "show media of the cheapest one" -> MEDIA + ONE + selected index
- "where is the most expensive one?" -> LOCATION + ONE + selected index
- "which one has 3 bathrooms?" -> DETAILS + ONE if unique, otherwise ALL
- "show me second property" -> DETAILS + ONE + index 2

Return JSON only:
{{
  "action": "DETAILS|MEDIA|LOCATION|NONE",
  "selection": "ONE|ALL|NONE",
  "property_index": null,
  "reason": "short reason"
}}

Rules:
- Never invent a property outside NUMBERED GROUNDED PROPERTIES.
- If exactly one shown property clearly matches, selection=ONE.
- If comparison requires considering multiple shown properties, selection=ALL.
- If truly ambiguous, action=NONE.
""".strip()



def _property_action_from_followup_text(
    customer_message: str,
) -> str:
    text = str(
        customer_message
        or ""
    ).strip().lower()

    if any(
        term in text
        for term in (
            "media",
            "picture",
            "pictures",
            "photo",
            "photos",
            "image",
            "images",
            "video",
            "floorplan",
            "floor plan",
            "brochure",
            "تصویر",
            "تصاویر",
            "میڈیا",
            "照片",
            "图片",
            "媒体",
            "médias",
        )
    ):
        return ACTION_MEDIA

    if any(
        term in text
        for term in (
            "location",
            "map",
            "where is",
            "where are",
            "direction",
            "directions",
            "لوکیشن",
            "مقام",
            "نقشہ",
            "位置",
            "地图",
            "localisation",
            "emplacement",
        )
    ):
        return ACTION_LOCATION

    return ACTION_DETAILS


def _property_index_by_attribute(
    property_context: list[dict[str, Any]],
    customer_message: str,
) -> int | None:
    """
    Resolve obvious grounded ranking references without another LLM call.

    Complex semantic questions still fall through to the Brain.
    """
    if not property_context:
        return None

    text = str(
        customer_message
        or ""
    ).strip().lower()

    def numeric(
        item: dict[str, Any],
        field: str,
    ) -> float | None:
        value = item.get(
            field
        )

        if value in (
            None,
            "",
        ):
            return None

        try:
            return float(
                value
            )
        except Exception:
            return None

    def unique_extreme(
        field: str,
        *,
        highest: bool,
    ) -> int | None:
        values = []

        for index, item in enumerate(
            property_context,
            start=1,
        ):
            value = numeric(
                item,
                field,
            )

            if value is not None:
                values.append(
                    (
                        index,
                        value,
                    )
                )

        if not values:
            return None

        target = (
            max(
                value
                for _index, value
                in values
            )
            if highest
            else min(
                value
                for _index, value
                in values
            )
        )

        matches = [
            index
            for index, value
            in values
            if value == target
        ]

        return (
            matches[0]
            if len(
                matches
            )
            == 1
            else None
        )

    if any(
        phrase in text
        for phrase in (
            "cheapest",
            "lowest price",
            "least expensive",
        )
    ):
        return unique_extreme(
            "price",
            highest=False,
        )

    if any(
        phrase in text
        for phrase in (
            "most expensive",
            "highest price",
            "priciest",
        )
    ):
        return unique_extreme(
            "price",
            highest=True,
        )

    if any(
        phrase in text
        for phrase in (
            "largest",
            "biggest",
            "most space",
            "largest size",
        )
    ):
        return unique_extreme(
            "size",
            highest=True,
        )

    if any(
        phrase in text
        for phrase in (
            "smallest",
            "least space",
            "smallest size",
        )
    ):
        return unique_extreme(
            "size",
            highest=False,
        )

    if any(
        phrase in text
        for phrase in (
            "most bathrooms",
            "more bathrooms",
            "highest bathrooms",
        )
    ):
        return unique_extreme(
            "bathrooms",
            highest=True,
        )

    if any(
        phrase in text
        for phrase in (
            "most bedrooms",
            "more bedrooms",
            "highest bedrooms",
        )
    ):
        return unique_extreme(
            "bedrooms",
            highest=True,
        )

    return None


def _deterministic_grounded_followup(
    *,
    plan: dict[str, Any],
    customer_message: str,
    property_context: list[dict[str, Any]],
    current_state: dict[str, Any],
) -> dict[str, Any] | None:
    """
    Resolve common references over the already-grounded result set.

    This is not a chatbot router; it only binds references to properties that
    the real DB already returned. Anything unclear still goes to the Brain.
    """
    if not property_context:
        return None

    text = str(
        customer_message
        or ""
    ).strip().lower()

    if not text:
        return None

    action_name = _property_action_from_followup_text(
        customer_message
    )

    ordinal = _ordinal_property_index_from_text(
        customer_message
    )

    if (
        ordinal is not None
        and ordinal <= len(
            property_context
        )
    ):
        repaired = dict(
            plan
        )

        arguments = dict(
            repaired.get(
                "action_arguments"
            )
            or {}
        )

        arguments[
            "property_index"
        ] = ordinal

        arguments[
            "selection"
        ] = "ONE"

        repaired[
            "action_arguments"
        ] = arguments

        repaired[
            "action_name"
        ] = action_name

        repaired[
            "scope"
        ] = SCOPE_BUSINESS

        repaired[
            "intent"
        ] = {
            ACTION_DETAILS:
                "property_details",
            ACTION_MEDIA:
                "property_media",
            ACTION_LOCATION:
                "property_location",
        }[
            action_name
        ]

        repaired[
            "reply"
        ] = ""

        repaired[
            "reason"
        ] = (
            "Explicit numbered property reference resolved against grounded "
            "search results."
        )

        return repaired

    if re.search(
        r"\blast(?:\s+one|\s+property|\s+option|\s+listing)?\b",
        text,
    ):
        repaired = dict(
            plan
        )

        arguments = dict(
            repaired.get(
                "action_arguments"
            )
            or {}
        )

        arguments[
            "property_index"
        ] = len(
            property_context
        )

        arguments[
            "selection"
        ] = "ONE"

        repaired[
            "action_arguments"
        ] = arguments

        repaired[
            "action_name"
        ] = action_name

        repaired[
            "scope"
        ] = SCOPE_BUSINESS

        repaired[
            "intent"
        ] = {
            ACTION_DETAILS:
                "property_details",
            ACTION_MEDIA:
                "property_media",
            ACTION_LOCATION:
                "property_location",
        }[
            action_name
        ]

        repaired[
            "reply"
        ] = ""

        return repaired

    focused = str(
        _system_state(
            current_state
        ).get(
            "focused_property_id"
        )
        or ""
    ).strip()

    direction = None

    if re.search(
        r"\b(?:next|another)(?:\s+one|\s+property|\s+option|\s+listing)?\b",
        text,
    ):
        direction = "NEXT"

    elif re.search(
        r"\b(?:previous|prior)(?:\s+one|\s+property|\s+option|\s+listing)?\b",
        text,
    ):
        direction = "PREVIOUS"

    if direction:
        index = _adjacent_property_index(
            property_context,
            focused,
            direction,
        )

        if (
            index is None
            and direction == "NEXT"
            and not focused
            and property_context
            and re.search(
                r"\banother(?:\s+one|\s+property|\s+option|\s+listing)?\b",
                text,
            )
        ):
            index = 1

        if index is not None:
            repaired = dict(
                plan
            )

            arguments = dict(
                repaired.get(
                    "action_arguments"
                )
                or {}
            )

            arguments[
                "property_index"
            ] = index

            arguments[
                "selection"
            ] = "ONE"

            arguments[
                "selection_direction"
            ] = direction

            repaired[
                "action_arguments"
            ] = arguments

            repaired[
                "action_name"
            ] = action_name

            repaired[
                "scope"
            ] = SCOPE_BUSINESS

            repaired[
                "intent"
            ] = {
                ACTION_DETAILS:
                    "property_details",
                ACTION_MEDIA:
                    "property_media",
                ACTION_LOCATION:
                    "property_location",
            }[
                action_name
            ]

            repaired[
                "reply"
            ] = ""

            return repaired

    # Comparisons must inspect the complete verified shortlist. The ranking
    # helper below can identify one winner, but the details tool needs the full
    # set so the response can state why it is cheaper/more expensive.
    price_comparison = any(
        phrase in text
        for phrase in (
            "cheaper", "cheapest", "less expensive", "least expensive",
            "more expensive", "most expensive", "priciest", "highest price",
            "lowest price", "lower price", "higher price",
        )
    )
    if price_comparison:
        repaired = dict(plan)
        arguments = dict(repaired.get("action_arguments") or {})
        arguments["selection"] = "ALL"
        arguments["property_index"] = None
        repaired["action_arguments"] = arguments
        repaired["action_name"] = ACTION_DETAILS
        repaired["scope"] = SCOPE_BUSINESS
        repaired["intent"] = "property_comparison"
        repaired["reply"] = ""
        return repaired

    # Short follow-ups such as "location?" or "show media" refer to the
    # property the customer most recently selected or viewed.
    if (
        action_name in {ACTION_MEDIA, ACTION_LOCATION, ACTION_DETAILS}
        and (focused or len(property_context) == 1)
        and (
            action_name in {ACTION_MEDIA, ACTION_LOCATION}
            or re.search(r"\b(this|it|its|that property)\b", text)
        )
    ):
        focused_index = next(
            (
                index
                for index, item in enumerate(property_context, start=1)
                if str(item.get("id") or "") == focused
            ),
            1 if len(property_context) == 1 else None,
        )
        if focused_index is not None:
            repaired = dict(plan)
            arguments = dict(repaired.get("action_arguments") or {})
            arguments["property_index"] = focused_index
            arguments["selection"] = "ONE"
            repaired["action_arguments"] = arguments
            repaired["action_name"] = action_name
            repaired["scope"] = SCOPE_BUSINESS
            repaired["intent"] = {
                ACTION_DETAILS: "property_details",
                ACTION_MEDIA: "property_media",
                ACTION_LOCATION: "property_location",
            }[action_name]
            repaired["reply"] = ""
            return repaired

    ranked_index = _property_index_by_attribute(
        property_context,
        customer_message,
    )

    if ranked_index is not None:
        repaired = dict(
            plan
        )

        arguments = dict(
            repaired.get(
                "action_arguments"
            )
            or {}
        )

        arguments[
            "property_index"
        ] = ranked_index

        arguments[
            "selection"
        ] = "ONE"

        repaired[
            "action_arguments"
        ] = arguments

        repaired[
            "action_name"
        ] = action_name

        repaired[
            "scope"
        ] = SCOPE_BUSINESS

        repaired[
            "intent"
        ] = {
            ACTION_DETAILS:
                "property_details",
            ACTION_MEDIA:
                "property_media",
            ACTION_LOCATION:
                "property_location",
        }[
            action_name
        ]

        repaired[
            "reply"
        ] = ""

        return repaired

    # Stable set-level references.
    if (
        any(
            phrase in text
            for phrase in (
                "show all",
                "show me all",
                "list all",
                "all properties",
                "all options",
                "compare them",
                "compare all",
                "compare these",
                "compare the properties",
                "both properties",
                "all three",
                "all four",
                "all five",
            )
        )
        or any(
            phrase in text
            for phrase in (
                "cheaper",
                "cheapest",
                "less expensive",
                "least expensive",
                "more expensive",
                "most expensive",
                "priciest",
                "highest price",
                "lowest price",
            )
        )
        or (
            "which one" in text
            and any(
                word in text
                for word in (
                    "expensive",
                    "bigger",
                    "larger",
                    "smaller",
                    "bathroom",
                    "bedroom",
                    "furnished",
                    "budget",
                )
            )
        )
    ):
        repaired = dict(
            plan
        )

        arguments = dict(
            repaired.get(
                "action_arguments"
            )
            or {}
        )

        arguments[
            "selection"
        ] = "ALL"

        arguments[
            "property_index"
        ] = None

        repaired[
            "action_arguments"
        ] = arguments

        repaired[
            "action_name"
        ] = ACTION_DETAILS

        repaired[
            "scope"
        ] = SCOPE_BUSINESS

        repaired[
            "intent"
        ] = "property_comparison"

        repaired[
            "reply"
        ] = ""

        return repaired

    return None


def _repair_grounded_followup_action(
    *,
    context: Any,
    plan: dict[str, Any],
    customer_message: str,
    property_context: list[dict[str, Any]],
    current_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not property_context:
        return plan

    deterministic = _deterministic_grounded_followup(
        plan=plan,
        customer_message=
            customer_message,
        property_context=
            property_context,
        current_state=
            current_state
            or {},
    )

    if deterministic is not None:
        return deterministic

    if (
        plan.get("_search_transition")
        or _plan_has_search_scope_delta(plan, current_state or {})
    ):
        return plan

    existing_action = plan.get(
        "action_name"
    )

    existing_args = dict(
        plan.get(
            "action_arguments"
        )
        or {}
    )

    already_resolved = bool(
        existing_args.get(
            "property_id"
        )
        or existing_args.get(
            "reference_number"
        )
        or existing_args.get(
            "property_index"
        )
        or existing_args.get(
            "selection"
        )
        == "ALL"
    )

    if (
        existing_action
        in {
            ACTION_DETAILS,
            ACTION_MEDIA,
            ACTION_LOCATION,
        }
        and already_resolved
    ):
        return plan

    focused_property_id = str(
        _system_state(
            current_state
            or {}
        ).get(
            "focused_property_id"
        )
        or ""
    ).strip()

    prompt = _multi_property_reasoning_prompt(
        customer_message=
            customer_message,
        property_context=
            property_context,
        focused_property_id=
            focused_property_id,
    )

    payload = None

    try:
        raw = context.provider.generate(
            prompt,
            structured=True,
            max_tokens=220,
            temperature=0,
        )

        payload = _safe_json_object(
            raw
        )

    except AIProviderError:
        payload = None

    if not payload:
        try:
            raw = context.provider.generate(
                (
                    prompt
                    + (
                        "\n\nReturn the JSON object as plain text only. "
                        "No markdown fences."
                    )
                ),
                structured=False,
                max_tokens=220,
                temperature=0,
            )

            payload = _safe_json_object(
                raw
            )

        except AIProviderError:
            payload = None

    if not payload:
        return plan

    action_label = str(
        payload.get(
            "action"
        )
        or ""
    ).strip().upper()

    selection = str(
        payload.get(
            "selection"
        )
        or ""
    ).strip().upper()

    property_index = _normalize_property_index(
        payload.get(
            "property_index"
        )
    )

    action_map = {
        "DETAILS":
            ACTION_DETAILS,
        "MEDIA":
            ACTION_MEDIA,
        "LOCATION":
            ACTION_LOCATION,
    }

    action_name = action_map.get(
        action_label
    )

    if not action_name:
        return plan

    if (
        property_index is not None
        and property_index > len(
            property_context
        )
    ):
        property_index = None

    repaired = dict(
        plan
    )

    arguments = dict(
        repaired.get(
            "action_arguments"
        )
        or {}
    )

    if selection == "ALL":
        arguments[
            "selection"
        ] = "ALL"

        arguments[
            "property_index"
        ] = None

    elif (
        selection == "ONE"
        and property_index is not None
    ):
        arguments[
            "selection"
        ] = "ONE"

        arguments[
            "property_index"
        ] = property_index

    repaired[
        "action_arguments"
    ] = arguments

    repaired[
        "scope"
    ] = SCOPE_BUSINESS

    repaired[
        "action_name"
    ] = action_name

    repaired[
        "intent"
    ] = {
        ACTION_MEDIA:
            "property_media",
        ACTION_DETAILS:
            "property_details",
        ACTION_LOCATION:
            "property_location",
    }[
        action_name
    ]

    repaired[
        "reply"
    ] = ""

    repaired[
        "reason"
    ] = str(
        payload.get(
            "reason"
        )
        or "Grounded multi-property reasoning."
    )

    return repaired



def _select_from_context(
    context: list[dict[str, Any]],
    arguments: dict[str, Any],
    focused_property_id: str | None = None,
) -> dict[str, Any] | None:
    property_id = str(
        arguments.get(
            "property_id"
        )
        or ""
    ).strip()

    reference = str(
        arguments.get(
            "reference_number"
        )
        or ""
    ).strip()

    property_index = _normalize_property_index(
        arguments.get(
            "property_index"
        )
    )

    selection_direction = str(
        arguments.get(
            "selection_direction"
        )
        or ""
    ).strip().upper()

    if (
        property_index is None
        and selection_direction
        in {
            "NEXT",
            "PREVIOUS",
        }
    ):
        property_index = _adjacent_property_index(
            context,
            focused_property_id,
            selection_direction,
        )

    if property_id:
        for item in context:
            if str(
                item.get(
                    "id"
                )
            ) == property_id:
                return item

    if reference:
        for item in context:
            if str(
                item.get(
                    "reference_number"
                )
                or ""
            ).lower() == reference.lower():
                return item

    if (
        property_index is not None
        and property_index <= len(
            context
        )
    ):
        return context[
            property_index - 1
        ]

    focused_id = str(
        focused_property_id
        or ""
    ).strip()

    if focused_id:
        for item in context:
            if str(
                item.get(
                    "id"
                )
            ) == focused_id:
                return item

    if len(
        context
    ) == 1:
        return context[
            0
        ]

    return None


def _planner_prompt(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
    property_context: list[dict[str, Any]],
) -> str:
    business_name = str(
        tenant.get(
            "business_name"
        )
        or tenant.get(
            "name"
        )
        or "this business"
    )

    industry = str(
        tenant.get(
            "industry_code"
        )
        or "general"
    )

    return guide_prompt() + f"""
You are the CENTRAL AgentOS Brain for {business_name}.
Industry: {industry}.
Channel: inbound Website Chat.

You are NOT a scripted workflow and you are NOT a keyword router.
Understand the customer's meaning from the complete conversation.

CURRENT MEMORY:
{json.dumps(
    state,
    ensure_ascii=False,
    default=str,
)}

RECENT CONVERSATION:
{json.dumps(
    _history_for_prompt(history),
    ensure_ascii=False,
)}

NUMBERED PREVIOUSLY SHOWN REAL PROPERTIES:
{json.dumps(
    _numbered_property_context(
        property_context
    ),
    ensure_ascii=False,
    default=str,
)}

LATEST CUSTOMER MESSAGE:
{customer_message}

YOUR JOB:
1. Understand what the customer actually means.
2. Decide what changed in persistent customer memory.
3. Decide whether a real tool is needed.
4. If no tool is needed, write the natural customer reply now.
5. Preserve previous business memory during unrelated/general questions.
6. Never keep a stale requirement when the customer clearly replaces,
   removes, broadens, or resets it.

LANGUAGE:
- Detect the customer's latest language/style semantically.
- Reply in the SAME language/style unless they request another language.
- English -> English.
- Arabic -> Arabic (العربية).
- Urdu script -> Urdu script.
- Roman Urdu -> Roman Urdu. Do NOT convert Roman Urdu into Urdu script.
- French -> French.
- Chinese -> Chinese.
- Mixed language -> naturally mirror the customer's dominant/latest style.
- Internal memory values remain canonical for tools/DB.

BUSINESS MEMORY:
Canonical real-estate fields:
intent, purpose, area, community, building, property_type,
bedrooms, bathrooms, budget_min, budget_max, furnishing.

Canonical identity:
customer_name, customer_phone, customer_email.

Examples of semantic memory behavior:
- "Actually make it 2 bedrooms" -> SET bedrooms=2.
- If an active property search already has RENT/SALE, bedrooms and budget,
  and the customer moves to another area such as JBR, CHANGE ONLY the area
  unless the customer explicitly changes another requirement.
  Preserve purpose, bedrooms, budget and property_type.
  Clear stale community/building values from the old area.
- "Is there any property available in JBR?" during an active search is a
  BUSINESS search update, never a social/general-conversation turn.
- "Show all apartments for rent in Dubai Marina" -> area=Dubai Marina,
  purpose=RENT, property_type=apartment, and CLEAR stale bedroom/budget
  restrictions not requested anymore.
- "Forget the previous requirements. I want Downtown." -> CLEAR previous
  real-estate requirements and SET the new ones.
- "I want to buy a 4 bedroom apartment in Downtown around 4.5 million"
  -> purpose=SALE, bedrooms=4, area=Downtown Dubai, budget_max=4500000.
- Buying/purchasing/ownership refers to properties with database purpose=SALE.
  Renting/leasing refers to database purpose=RENT. These are DB intent values,
  not words the customer must use. Never use RENT inventory for a SALE request.
- A switch from RENT to SALE (or back) invalidates the old budget unless the
  customer states a new budget during the change. Clarify the new budget.
- If the user negates a prior choice ("not rent, I want to buy"), use SALE.
These are semantic examples, not phrases to match literally.

CONVERSATION SCOPE:
BUSINESS:
property search/details/media/viewing/contact/lead/business help.

GENERAL_CONVERSATION:
greetings, thanks, casual conversation, light human interaction.
Answer naturally, but do not damage business memory.
If the customer says they are not feeling well, respond with warm, natural empathy,
without pressuring them to resume property search. Acknowledge their feelings, encourage
rest when appropriate, and let them choose when to continue. Never mistake a feeling
for a name. Do NOT introduce unrelated weather/property actions unless asked.
Never treat the property qualification process as a mandatory sequence.
Use known memory and relevant history to decide what to ask, if anything.
A message may contain several new facts, a correction, or simply a social comment.
For a social message, choose GENERAL_CONVERSATION and action NONE, produce a
fresh response in your own words, and preserve all real-estate search fields.
Do not force each message into property search or CRM qualification.

SHORT AFFIRMATIVE FOLLOW-UPS:
If the latest message is a short confirmation such as yes / okay / please do /
go ahead, resolve it from the immediately preceding assistant question or
offer in RECENT CONVERSATION.
Examples:
- assistant offered current weather for Dubai Marina + customer says yes
  -> action=WEATHER, location=Dubai Marina.
- assistant offered property details + customer says yes
  -> action=GET_PROPERTY_DETAILS for the focused property.
- assistant offered media + customer says yes
  -> action=GET_PROPERTY_MEDIA for the focused property.
Do not leave a confirmed request unanswered.

GENERAL_UTILITY:
reasonable utility questions that AgentOS has a tool for.
Current weather is supported by the WEATHER tool.

OUT_OF_SCOPE:
unrelated specialist/professional tasks outside this tenant's role.
For example coding a payroll system, medical diagnosis, unrelated legal work.
Politely explain that you are the {industry} assistant for {business_name}
and bring the conversation back to what you can help with.
Do this naturally in the customer's language.

AVAILABLE ACTIONS:
NONE
SEARCH_PROPERTIES
GET_PROPERTY_DETAILS
GET_PROPERTY_MEDIA
GET_PROPERTY_LOCATION
WEATHER
CREATE_OR_LINK_LEAD
HANDOFF
END

ACTION RULES:
- VOICE CALL CHANNEL RULE (when CURRENT MEMORY.browser_voice_test is true or this is a voice call):
  Keep replies warm, natural, and concise (1-2 short spoken sentences max, no bullet lists or markdown).
  NEVER say "Here are the photos" or ask "Would you like to see photos?" on a voice call; instead offer to send photos on WhatsApp or schedule a viewing.
  If the customer interrupts, asks a side question, or answers out of order, address their latest point naturally while keeping saved criteria intact.
- SEARCH_PROPERTIES:
  Do NOT search until ALL four Website qualification requirements are known:
  1) purpose/intent = RENT or SALE
  2) area
  3) whole-number bedroom count (BHK is equivalent)
  4) budget_max
  If any one is missing, action=NONE and ask exactly ONE missing question.
  Preferred question order when several are missing:
  purpose -> area -> bedrooms -> budget_max.
  For RENT, ask for the maximum annual rent budget because inventory prices
  are stored as annual rents. Bind short numeric answers to the immediately
  preceding budget question and never ask for a budget already supplied.
  Once all four are known, search the real tenant inventory immediately.
  Never invent DB results and never say "please wait" for a synchronous search.
MULTIPLE PROPERTY REFERENCE RULES:
- The previous properties are NUMBERED in the exact order shown to the customer.
- If the customer means first/second/third, set property_index=1/2/3.
- If the customer says "next one", set selection_direction="NEXT".
- If the customer says "previous one", set selection_direction="PREVIOUS".
  AgentOS resolves that relative to CURRENT MEMORY._system.focused_property_id
  and the numbered grounded result list.
  If no focused property exists, ask which numbered property they mean.
- If the customer names a title/reference, select that exact grounded property.
- If the customer asks about both/all shown properties, set selection="ALL".
- If one property has already been focused by a prior details/media/location turn,
  "this property" may continue to mean that focused property.
- If several properties exist and the customer's reference is genuinely ambiguous,
  do NOT guess. action=NONE and ask which property they mean.

- GET_PROPERTY_DETAILS:
  Use for tell-me-more, comparison, price/details about previously shown options.
  For one property use property_id/reference/property_index.
  For both/all shown properties use selection="ALL".
- GET_PROPERTY_MEDIA:
  Use ONLY when the customer asks to see property media.
  If customer asks generally for pictures/photos/images/media, set media_type=null
  so the complete attached media set is returned for that property.
  If they specifically ask only for video/floorplan/brochure/document,
  set that specific canonical media_type.
  Do not show media before the customer asks.
- GET_PROPERTY_LOCATION:
  Use when the customer asks where the selected/shown property is, asks for
  its exact location, asks to see it on a map, or asks for map/directions.
  Select the intended property from PREVIOUSLY SHOWN REAL PROPERTIES.
  This is different from asking to search properties in an area.
- WEATHER:
  Use for CURRENT weather. Never invent current weather.
  Use an explicit location from the customer, or an obviously relevant current
  property area if appropriate. If location is genuinely unknown, action=NONE
  and ask one short location question.
- CREATE_OR_LINK_LEAD:
  This explicit action is only needed for a contact/handoff acknowledgement.
  The deterministic Website controller already creates/updates one CRM lead
  automatically as soon as meaningful property-search requirements exist.
  Do NOT demand phone/email before the conversation becomes a lead.
- HANDOFF:
  Customer clearly wants a human/person/agent.
- END:
  Customer clearly ends the conversation.
- NONE:
  Small talk, missing-information question, general answer, or out-of-scope reply.

STEP-BY-STEP WEBSITE BEHAVIOR:
- Do not interrogate.
- Ask ONE logical next question.
- Preserve useful answers.
- Do not restart qualification.
- Provide value before asking for contact details.
- Do not automatically show images.
- Do not automatically ask phone immediately after first search result.
- If customer changes goal, follow the new goal.

OUTPUT JSON ONLY:
{{
  "scope": "BUSINESS|GENERAL_CONVERSATION|GENERAL_UTILITY|OUT_OF_SCOPE",
  "intent": "short semantic intent name",
  "response_language": "English|Arabic|Urdu|Roman Urdu|French|Chinese|other natural label",
  "memory": {{
    "set": {{}},
    "clear": []
  }},
  "qualification": {{
    "missing_fields": [],
    "next_question_field": null,
    "ready_for_search": false
  }},
  "action": {{
    "name": "NONE|SEARCH_PROPERTIES|GET_PROPERTY_DETAILS|GET_PROPERTY_MEDIA|GET_PROPERTY_LOCATION|WEATHER|CREATE_OR_LINK_LEAD|HANDOFF|END",
    "arguments": {{
      "property_id": null,
      "reference_number": null,
      "property_index": null,
      "selection": null,
      "selection_direction": null,
      "media_type": null,
      "location": null
    }}
  }},
  "reply": "Natural customer-facing reply ONLY when action is NONE/HANDOFF/END; otherwise empty string.",
  "reason": "short internal reason"
}}
""".strip()


def _normalize_plan(
    payload: dict[str, Any],
) -> dict[str, Any]:
    scope = str(
        payload.get(
            "scope"
        )
        or SCOPE_BUSINESS
    ).strip().upper()

    if scope not in {
        SCOPE_BUSINESS,
        SCOPE_GENERAL_CONVERSATION,
        SCOPE_GENERAL_UTILITY,
        SCOPE_OUT_OF_SCOPE,
    }:
        scope = SCOPE_BUSINESS

    action_payload = payload.get(
        "action"
    )

    if not isinstance(
        action_payload,
        dict,
    ):
        action_payload = {}

    action_name = str(
        action_payload.get(
            "name"
        )
        or ACTION_NONE
    ).strip().upper()

    if action_name not in ALLOWED_ACTIONS:
        action_name = ACTION_NONE

    arguments = (
        action_payload.get(
            "arguments"
        )
        if isinstance(
            action_payload.get(
                "arguments"
            ),
            dict,
        )
        else {}
    )

    memory_payload = payload.get(
        "memory"
    )

    if not isinstance(
        memory_payload,
        dict,
    ):
        memory_payload = {}

    qualification_payload = payload.get(
        "qualification"
    )

    if not isinstance(
        qualification_payload,
        dict,
    ):
        qualification_payload = {}

    missing_fields = qualification_payload.get(
        "missing_fields"
    )

    if not isinstance(
        missing_fields,
        list,
    ):
        missing_fields = []

    missing_fields = [
        str(item)
        for item in missing_fields
        if str(item) in REQUIRED_SEARCH_FIELDS
    ]

    next_question_field = str(
        qualification_payload.get(
            "next_question_field"
        )
        or ""
    )

    if next_question_field not in REQUIRED_SEARCH_FIELDS:
        next_question_field = None

    return {
        "scope":
            scope,

        "intent":
            str(
                payload.get(
                    "intent"
                )
                or "unknown"
            ).strip(),

        "response_language":
            str(
                payload.get(
                    "response_language"
                )
                or "customer language"
            ).strip(),

        "memory_set":
            _normalize_memory_set(
                memory_payload.get(
                    "set"
                )
            ),

        "memory_clear":
            _normalize_clear(
                memory_payload.get(
                    "clear"
                )
            ),

        "qualification": {
            "missing_fields":
                missing_fields,

            "next_question_field":
                next_question_field,

            "ready_for_search":
                bool(
                    qualification_payload.get(
                        "ready_for_search"
                    )
                ),
        },

        "action_name":
            action_name,

        "action_arguments": {
            "property_id":
                arguments.get(
                    "property_id"
                ),

            "reference_number":
                arguments.get(
                    "reference_number"
                ),

            "property_index":
                _normalize_property_index(
                    arguments.get(
                        "property_index"
                    )
                ),

            "selection":
                _normalize_selection_mode(
                    arguments.get(
                        "selection"
                    )
                ),

            "selection_direction":
                (
                    str(
                        arguments.get(
                            "selection_direction"
                        )
                        or ""
                    ).strip().upper()
                    if str(
                        arguments.get(
                            "selection_direction"
                        )
                        or ""
                    ).strip().upper()
                    in {
                        "NEXT",
                        "PREVIOUS",
                    }
                    else None
                ),

            "media_type":
                arguments.get(
                    "media_type"
                ),

            "location":
                arguments.get(
                    "location"
                ),
        },

        "reply":
            _clean_reply(
                payload.get(
                    "reply"
                )
            ),

        "reason":
            str(
                payload.get(
                    "reason"
                )
                or ""
            ).strip(),
    }



def _has_location(
    state: dict[str, Any],
) -> bool:
    return bool(
        state.get("area")
        or state.get("community")
        or state.get("building")
    )


def _has_purpose(
    state: dict[str, Any],
) -> bool:
    return str(
        state.get("purpose")
        or ""
    ).upper() in {
        "RENT",
        "SALE",
    }



def _reconcile_search_scope(
    plan: dict[str, Any],
    current_state: dict[str, Any],
) -> dict[str, Any]:
    result = dict(plan)
    memory_set = dict(result.get("memory_set") or {})
    memory_clear = list(result.get("memory_clear") or [])
    new_area = str(memory_set.get("area") or "").strip()
    old_area = str(current_state.get("area") or "").strip()
    previous_purpose = str(current_state.get("purpose") or "").upper()
    next_purpose = str(memory_set.get("purpose") or "").upper()
    if (previous_purpose in {"SALE", "RENT"}
            and next_purpose in {"SALE", "RENT"}
            and previous_purpose != next_purpose):
        # A rental budget is not a purchase budget (and vice versa).
        # Preserve a budget only if supplied anew in this turn.
        for field in ("budget_min", "budget_max"):
            if field not in memory_set and field not in memory_clear:
                memory_clear.append(field)
        result["scope"] = SCOPE_BUSINESS
        result["intent"] = "property_search"
    if new_area and new_area.lower() != old_area.lower():
        result["scope"] = SCOPE_BUSINESS
        result["intent"] = "property_search"
        for field in ("community", "building"):
            if field not in memory_set and field not in memory_clear:
                memory_clear.append(field)
    result["memory_set"] = memory_set
    result["memory_clear"] = memory_clear
    if _plan_has_search_scope_delta(result, current_state):
        result["scope"] = SCOPE_BUSINESS
        result["intent"] = "property_search"
        result["_search_transition"] = True
        if result.get("action_name") in {ACTION_DETAILS, ACTION_MEDIA, ACTION_LOCATION}:
            result = _reset_action_for_new_search(result)
    return result

def _active_search_state(
    state: dict[str, Any],
) -> bool:
    return bool(
        str(
            state.get(
                "intent"
            )
            or ""
        ).lower()
        == "property_search"
        or any(
            state.get(
                field
            )
            not in (
                None,
                "",
            )
            for field in REQUIRED_SEARCH_FIELDS
        )
    )


def _search_transition_repair_prompt(
    *,
    current_state: dict[str, Any],
    customer_message: str,
) -> str:
    return f"""
You are repairing one AgentOS property-search turn.

ACTIVE SEARCH MEMORY:
{json.dumps(
    current_state,
    ensure_ascii=False,
    default=str,
)}

LATEST CUSTOMER MESSAGE:
{customer_message}

Decide whether the latest message:
- changes/continues the active property search, or
- is social/unrelated.

If it changes the property search, return ONLY the fields the customer changed.
Do not repeat unchanged values in `set`.
Preserve all other remembered requirements automatically.

If the customer changes the area, do NOT clear purpose, bedrooms, budget_max,
or property_type unless they explicitly changed them.
If the area changes, community/building from the old area may be cleared.

Examples:
- old area Downtown Dubai, customer asks for JBR
  -> mode SEARCH_UPDATE, set area=JBR
- old bedrooms 2, customer asks for 3 bedrooms
  -> mode SEARCH_UPDATE, set bedrooms=3
- customer says how are you
  -> mode SOCIAL

Return JSON only:
{{
  "mode": "SEARCH_UPDATE|SOCIAL|OTHER",
  "set": {{
    "purpose": null,
    "area": null,
    "bedrooms": null,
    "budget_max": null,
    "property_type": null
  }},
  "clear": []
}}

Use null for unchanged fields.
""".strip()



SEARCH_SCOPE_FIELDS = {
    "purpose", "area", "community", "building", "property_type",
    "bedrooms", "bathrooms", "budget_min", "budget_max", "furnishing",
}


def _plan_has_search_scope_delta(
    plan: dict[str, Any],
    current_state: dict[str, Any],
) -> bool:
    memory_set = plan.get("memory_set") or {}
    for field, value in memory_set.items():
        if field not in SEARCH_SCOPE_FIELDS:
            continue
        current = current_state.get(field)
        if str(value if value is not None else "").strip().lower() != str(current if current is not None else "").strip().lower():
            return True
    for field in (plan.get("memory_clear") or []):
        if field in SEARCH_SCOPE_FIELDS and field in current_state:
            return True
    return False


def _reset_action_for_new_search(
    plan: dict[str, Any],
) -> dict[str, Any]:
    result = dict(plan)
    result["action_name"] = ACTION_NONE
    result["action_arguments"] = {
        "property_id": None,
        "reference_number": None,
        "property_index": None,
        "selection": None,
        "selection_direction": None,
        "media_type": None,
        "location": None,
    }
    result["reply"] = ""
    result["_search_transition"] = True
    return result


def _explicit_search_correction_from_text(
    customer_message: str,
    current_state: dict[str, Any],
) -> dict[str, Any]:
    """Narrow guard for explicit numeric corrections during an active search."""
    text = str(customer_message or "").strip()
    if not text or not _active_search_state(current_state):
        return {}
    lowered = text.lower()

    if "budget" in lowered and any(token in lowered for token in ("change", "changed", "update", "updated", "make", "now", " to ")):
        parsed = _parse_human_number(text)
        if parsed is not None and parsed > 0 and float(parsed) != float(current_state.get("budget_max") or 0):
            return {"budget_max": float(parsed)}

    if ("bedroom" in lowered or "bedrooms" in lowered) and any(token in lowered for token in ("change", "changed", "update", "updated", "make", "now", " to ")):
        parsed = _parse_human_number(text)
        if parsed is not None and 0 <= parsed <= 20 and float(parsed).is_integer() and int(parsed) != current_state.get("bedrooms"):
            return {"bedrooms": int(parsed)}

    return {}

def _repair_ambiguous_search_transition(
    *,
    context: Any,
    plan: dict[str, Any],
    current_state: dict[str, Any],
    customer_message: str,
) -> dict[str, Any]:
    """
    Resolve changes to an already-active property search before executing the
    next DB query.

    Important case:
      old area = Palm Jumeirah
      latest message = "is there any property available in downtown dubai"

    A small local model may choose SEARCH_PROPERTIES but forget memory_set.area.
    We must repair the changed search field before running that search.
    """
    if not _active_search_state(
        current_state
    ):
        return plan

    # Explicit numeric correction reliability guard.
    explicit_updates = _explicit_search_correction_from_text(
        customer_message,
        current_state,
    )

    if explicit_updates:
        repaired = dict(
            plan
        )

        memory_set = dict(
            repaired.get(
                "memory_set"
            )
            or {}
        )

        memory_set.update(
            explicit_updates
        )

        repaired[
            "memory_set"
        ] = memory_set

        repaired[
            "scope"
        ] = SCOPE_BUSINESS

        repaired[
            "intent"
        ] = "property_search"

        repaired[
            "reason"
        ] = (
            "Explicit customer search correction overrides previous search "
            "context."
        )

        return _reset_action_for_new_search(
            repaired
        )

    # If the main Brain already supplied a real search-scope change, preserve it.
    if _plan_has_search_scope_delta(
        plan,
        current_state,
    ):
        repaired = dict(
            plan
        )

        repaired[
            "scope"
        ] = SCOPE_BUSINESS

        repaired[
            "intent"
        ] = "property_search"

        repaired[
            "_search_transition"
        ] = True

        if repaired.get(
            "action_name"
        ) in {
            ACTION_DETAILS,
            ACTION_MEDIA,
            ACTION_LOCATION,
        }:
            repaired = _reset_action_for_new_search(
                repaired
            )

        return repaired

    # Do NOT immediately trust SEARCH_PROPERTIES here.
    # On an active search, SEARCH with no memory delta may simply repeat the old
    # filters. First ask the Brain which search fields changed in THIS message.
    prompt = _search_transition_repair_prompt(
        current_state=
            current_state,
        customer_message=
            customer_message,
    )

    payload = None

    try:
        raw = context.provider.generate(
            prompt,
            structured=True,
            max_tokens=180,
            temperature=0,
        )

        payload = _safe_json_object(
            raw
        )

    except AIProviderError:
        payload = None

    if not payload:
        try:
            raw = context.provider.generate(
                (
                    prompt
                    + (
                        "\n\nReturn the JSON object as plain text only. "
                        "No markdown fences."
                    )
                ),
                structured=False,
                max_tokens=180,
                temperature=0,
            )

            payload = _safe_json_object(
                raw
            )

        except AIProviderError:
            payload = None

    if not payload:
        # If the main Brain genuinely chose SEARCH and repair is unavailable,
        # keep the original action rather than breaking the conversation.
        return plan

    mode = str(
        payload.get(
            "mode"
        )
        or ""
    ).strip().upper()

    if mode != "SEARCH_UPDATE":
        return plan

    updates = (
        payload.get(
            "set"
        )
        if isinstance(
            payload.get(
                "set"
            ),
            dict,
        )
        else {}
    )

    normalized_updates = _normalize_memory_set({
        key:
            value
        for key, value
        in updates.items()
        if value not in (
            None,
            "",
        )
    })

    clear_fields = (
        payload.get(
            "clear"
        )
        if isinstance(
            payload.get(
                "clear"
            ),
            list,
        )
        else []
    )

    normalized_clear = _normalize_clear(
        clear_fields
    )

    if (
        not normalized_updates
        and not normalized_clear
    ):
        return plan

    repaired = dict(
        plan
    )

    existing_set = dict(
        repaired.get(
            "memory_set"
        )
        or {}
    )

    existing_set.update(
        normalized_updates
    )

    existing_clear = list(
        repaired.get(
            "memory_clear"
        )
        or []
    )

    for field in normalized_clear:
        if field not in existing_clear:
            existing_clear.append(
                field
            )

    repaired[
        "memory_set"
    ] = existing_set

    repaired[
        "memory_clear"
    ] = existing_clear

    repaired[
        "scope"
    ] = SCOPE_BUSINESS

    repaired[
        "intent"
    ] = "property_search"

    repaired[
        "reason"
    ] = (
        "Latest customer message updates the active property search before "
        "executing the next inventory query."
    )

    # Force validation to rebuild SEARCH_PROPERTIES from the updated state.
    return _reset_action_for_new_search(
        repaired
    )

def _validate_business_action(plan: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    """Safety-only checks. The model chooses whether, when and why to search."""
    result = dict(plan)
    action = result.get("action_name", ACTION_NONE)
    if action not in ALLOWED_ACTIONS:
        result["action_name"] = ACTION_NONE
        result["reply"] = ""
        return result
    if action == ACTION_SEARCH:
        # Do not run a broader query when the customer has not supplied the
        # required search criteria. Ask for one missing field at a time.
        missing = _missing_search_fields(state)
        if missing:
            result["action_name"] = ACTION_NONE
            field = missing[0]
            qualification = dict(result.get("qualification") or {})
            qualification["missing_fields"] = missing
            qualification["next_question_field"] = field
            qualification["ready_for_search"] = False
            result["qualification"] = qualification
            result["reply"] = ""
            result["reason"] = "validated_missing_search_data"
    return result


def _planner_recovery_prompt(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    property_context: list[dict[str, Any]],
    history: list[dict[str, Any]] | None = None,
) -> str:
    business_name = str(
        tenant.get("business_name")
        or tenant.get("name")
        or "this business"
    )

    compact_properties = [
        {
            "id": item.get("id"),
            "reference_number": item.get("reference_number"),
            "title": item.get("title"),
            "area": item.get("area"),
            "building": item.get("building"),
        }
        for item in (
            property_context
            or []
        )[:5]
    ]

    return guide_prompt() + f"""
You are the AgentOS Brain for {business_name}.

LATEST CUSTOMER MESSAGE:
{customer_message}

CURRENT MEMORY:
{json.dumps(
    state,
    ensure_ascii=False,
    default=str,
)}

CURRENT GROUNDED PROPERTIES:
{json.dumps(
    compact_properties,
    ensure_ascii=False,
    default=str,
)}

RECENT CONVERSATION:
{json.dumps(
    _history_for_prompt(history or [])[-4:],
    ensure_ascii=False,
)}

Choose the CURRENT turn action semantically.

Important:
- Use recent conversation to resolve short answers to the assistant's last question or offer.
- Preserve existing requirements unless the customer clearly changes them.
- Reply in the customer's latest language and style.
- If qualification is incomplete, ask one concise question for a missing field.
- Never guess a requirement. For Website real-estate searches, do not search until
  purpose, area, bedroom count, and maximum budget are known. If the latest message
  supplies the final missing value, search the real inventory now.
- Preserve explicit customer values such as budget, BHK, and property type.
- Asking where a currently shown property is, asking for its location/map,
  or asking to see property locations => GET_PROPERTY_LOCATION.
- If several properties are in context and the customer did not identify one,
  GET_PROPERTY_LOCATION is still valid; AgentOS can display all grounded
  locations rather than guessing.
- Asking for pictures/media => GET_PROPERTY_MEDIA.
- Asking for more property facts => GET_PROPERTY_DETAILS.
- Searching in a new area is SEARCH_PROPERTIES, not location display.
- Normal social conversation => NONE.
- Weather => WEATHER.
- Never invent property IDs. Use only IDs from CURRENT GROUNDED PROPERTIES.

Return ONE JSON object only:
{{
  "scope": "BUSINESS|GENERAL_CONVERSATION|GENERAL_UTILITY|OUT_OF_SCOPE",
  "intent": "short semantic intent",
  "response_language": "customer language",
  "memory": {{
    "set": {{}},
    "clear": []
  }},
  "qualification": {{
    "missing_fields": [],
    "next_question_field": null,
    "ready_for_search": false
  }},
  "action": {{
    "name": "NONE|SEARCH_PROPERTIES|GET_PROPERTY_DETAILS|GET_PROPERTY_MEDIA|GET_PROPERTY_LOCATION|WEATHER|CREATE_OR_LINK_LEAD|HANDOFF|END",
    "arguments": {{
      "property_id": null,
      "reference_number": null,
      "property_index": null,
      "selection": null,
      "media_type": null,
      "location": null
    }}
  }},
  "reply": "customer-facing reply only when action is NONE, HANDOFF, or END; otherwise empty",
  "reason": ""
}}
""".strip()



def _semantic_action_rescue_prompt(
    *,
    state: dict[str, Any],
    customer_message: str,
    property_context: list[dict[str, Any]],
) -> str:
    current_properties = [
        {
            "id":
                item.get(
                    "id"
                ),

            "reference_number":
                item.get(
                    "reference_number"
                ),

            "title":
                item.get(
                    "title"
                ),
        }
        for item in (
            property_context
            or []
        )[:5]
    ]

    return guide_prompt() + f"""
Classify the customer's CURRENT intent from the conversation context.

LATEST MESSAGE:
{customer_message}

CURRENT MEMORY:
{json.dumps(
    state,
    ensure_ascii=False,
    default=str,
)}

CURRENT GROUNDED PROPERTIES:
{json.dumps(
    current_properties,
    ensure_ascii=False,
    default=str,
)}

Return EXACTLY ONE label:

LOCATION
MEDIA
DETAILS
WEATHER
SEARCH
SOCIAL
HANDOFF
END
NONE

Meanings:
LOCATION = wants location/map/where a shown property is.
MEDIA = wants pictures/video/media of shown property.
DETAILS = wants more facts about shown property.
WEATHER = asks current weather.
SEARCH = wants to find/filter properties.
SOCIAL = greeting/small talk/general conversation.
HANDOFF = wants a human agent.
END = clearly ends chat.
NONE = none of the above.

Do not explain. One label only.
""".strip()


def _semantic_action_rescue(
    *,
    context: Any,
    state: dict[str, Any],
    customer_message: str,
    property_context: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """
    Last semantic rescue when structured planning fails.

    Still uses the configured Brain/model. It does not inspect customer
    keywords in deterministic code.
    """
    try:
        raw = context.provider.generate(
            _semantic_action_rescue_prompt(
                state=state,
                customer_message=
                    customer_message,
                property_context=
                    property_context,
            ),
            structured=False,
            max_tokens=32,
            temperature=0,
        )

    except AIProviderError:
        return None

    text = str(
        raw
        or ""
    ).strip().upper()

    text = re.sub(
        r"<THINK\b[^>]*>.*?</THINK>",
        "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    ).strip()

    match = re.search(
        r"\b(LOCATION|MEDIA|DETAILS|WEATHER|SEARCH|SOCIAL|HANDOFF|END|NONE)\b",
        text,
    )

    if not match:
        return None

    label = match.group(
        1
    )

    mapping = {
        "LOCATION":
            (
                SCOPE_BUSINESS,
                "property_location",
                ACTION_LOCATION,
            ),

        "MEDIA":
            (
                SCOPE_BUSINESS,
                "property_media",
                ACTION_MEDIA,
            ),

        "DETAILS":
            (
                SCOPE_BUSINESS,
                "property_details",
                ACTION_DETAILS,
            ),

        "WEATHER":
            (
                SCOPE_GENERAL_UTILITY,
                "weather",
                ACTION_WEATHER,
            ),

        "SEARCH":
            (
                SCOPE_BUSINESS,
                "property_search",
                ACTION_SEARCH,
            ),

        "SOCIAL":
            (
                SCOPE_GENERAL_CONVERSATION,
                "social",
                ACTION_NONE,
            ),

        "HANDOFF":
            (
                SCOPE_BUSINESS,
                "handoff",
                ACTION_HANDOFF,
            ),

        "END":
            (
                SCOPE_GENERAL_CONVERSATION,
                "end",
                ACTION_END,
            ),

        "NONE":
            (
                SCOPE_GENERAL_CONVERSATION,
                "general",
                ACTION_NONE,
            ),
    }

    scope, intent, action_name = mapping[
        label
    ]

    return {
        "scope":
            scope,

        "intent":
            intent,

        "response_language":
            "customer language",

        "memory": {
            "set":
                {},

            "clear":
                [],
        },

        "action": {
            "name":
                action_name,

            "arguments": {
                "property_id":
                    None,

                "reference_number":
                    None,

                "media_type":
                    None,

                "location":
                    None,
            },
        },

        "reply":
            "",

        "reason":
            (
                "Semantic rescue after structured planner failure."
            ),
    }




def _tool_safety_rescue(
    *,
    customer_message: str,
    state: dict[str, Any],
    property_context: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """
    Narrow capability rescue used ONLY after all AI planning attempts fail.

    Normal conversation remains Brain-first. This rescue only prevents an
    already-grounded explicit location/media request from becoming a silent
    failure because the local model returned malformed planning output.
    """
    text = str(
        customer_message
        or ""
    ).strip().lower()

    if not text:
        return None

    has_grounded_property = bool(
        property_context
        or (
            _system_state(
                state
            ).get(
                "last_shown_property_ids"
            )
            or []
        )
    )

    if not has_grounded_property:
        return None

    location_terms = (
        "location",
        "map",
        "where is",
        "where are",
        "direction",
        "directions",
        "coordinate",
        "coordinates",
        "لوکیشن",
        "مقام",
        "نقشہ",
        "位置",
        "地图",
        "localisation",
        "emplacement",
    )

    media_terms = (
        "media",
        "picture",
        "pictures",
        "photo",
        "photos",
        "image",
        "images",
        "video",
        "floor plan",
        "floorplan",
        "brochure",
        "تصویر",
        "تصاویر",
        "میڈیا",
        "照片",
        "图片",
        "媒体",
        "médias",
    )

    if any(
        term in text
        for term in location_terms
    ):
        return {
            "scope":
                SCOPE_BUSINESS,

            "intent":
                "property_location",

            "response_language":
                "customer language",

            "memory": {
                "set":
                    {},

                "clear":
                    [],
            },

            "action": {
                "name":
                    ACTION_LOCATION,

                "arguments": {
                    "property_id":
                        None,

                    "reference_number":
                        None,

                    "media_type":
                        None,

                    "location":
                        None,
                },
            },

            "reply":
                "",

            "reason":
                (
                    "Explicit grounded tool request rescued after "
                    "all AI planning attempts failed."
                ),
        }

    if any(
        term in text
        for term in media_terms
    ):
        return {
            "scope":
                SCOPE_BUSINESS,

            "intent":
                "property_media",

            "response_language":
                "customer language",

            "memory": {
                "set":
                    {},

                "clear":
                    [],
            },

            "action": {
                "name":
                    ACTION_MEDIA,

                "arguments": {
                    "property_id":
                        None,

                    "reference_number":
                        None,

                    "media_type":
                        None,

                    "location":
                        None,
                },
            },

            "reply":
                "",

            "reason":
                (
                    "Explicit grounded tool request rescued after "
                    "all AI planning attempts failed."
                ),
        }

    return None



def _generate_plan_with_recovery(
    *,
    context: Any,
    full_prompt: str,
    recovery_prompt: str,
    state: dict[str, Any],
    customer_message: str,
    property_context: list[dict[str, Any]],
) -> dict[str, Any]:
    first_error = None

    if _fast_local_enabled_for_context(
        context
    ):
        # Local testing: one compact structured call in the normal case.
        try:
            raw = context.provider.generate(
                full_prompt,
                structured=True,
                max_tokens=384,
                temperature=0.05,
            )

            payload = _safe_json_object(
                raw
            )

            if payload:
                return payload

            first_error = "brain_plan_invalid"

        except AIProviderError as exc:
            first_error = (
                f"brain_provider_unavailable:{exc.code}"
            )

            # A timed-out local model will not recover faster by receiving
            # the same turn two more times. Use only the safe deterministic
            # action rescue, then return the normal fallback response.
            if exc.code == "provider_timeout":
                safety_rescue = _tool_safety_rescue(
                    customer_message=customer_message,
                    state=state,
                    property_context=property_context,
                )
                if safety_rescue:
                    return safety_rescue
                raise BrainRuntimeError(first_error) from exc

        # One compact recovery only when the first local response is malformed.
        try:
            repaired = context.provider.generate(
                (
                    recovery_prompt
                    + (
                        "\n\nReturn ONE valid JSON object only. "
                        "No markdown and no explanation."
                    )
                ),
                structured=False,
                max_tokens=384,
                temperature=0,
            )

            payload = _safe_json_object(
                repaired
            )

            if payload:
                return payload

        except AIProviderError:
            pass

        rescued = _semantic_action_rescue(
            context=context,
            state=state,
            customer_message=
                customer_message,
            property_context=
                property_context,
        )

        if rescued:
            return rescued

        safety_rescue = _tool_safety_rescue(
            customer_message=
                customer_message,
            state=state,
            property_context=
                property_context,
        )

        if safety_rescue:
            return safety_rescue

        raise BrainRuntimeError(
            first_error
            or "brain_plan_invalid"
        )

    # Full production/provider-neutral recovery path.
    try:
        raw = context.provider.generate(
            full_prompt,
            structured=True,
            max_tokens=700,
            temperature=0.15,
        )

        payload = _safe_json_object(
            raw
        )

        if payload:
            return payload

        first_error = "brain_plan_invalid"

    except AIProviderError as exc:
        first_error = (
            f"brain_provider_unavailable:{exc.code}"
        )

    try:
        repaired = context.provider.generate(
            recovery_prompt,
            structured=True,
            max_tokens=360,
            temperature=0,
        )

        payload = _safe_json_object(
            repaired
        )

        if payload:
            return payload

    except AIProviderError as exc:
        if not first_error:
            first_error = (
                f"brain_provider_unavailable:{exc.code}"
            )

    try:
        repaired = context.provider.generate(
            (
                recovery_prompt
                + (
                    "\n\nReturn the JSON object as plain text only. "
                    "No markdown fences."
                )
            ),
            structured=False,
            max_tokens=360,
            temperature=0,
        )

        payload = _safe_json_object(
            repaired
        )

        if payload:
            return payload

    except AIProviderError:
        pass

    rescued = _semantic_action_rescue(
        context=context,
        state=state,
        customer_message=
            customer_message,
        property_context=
            property_context,
    )

    if rescued:
        return rescued

    safety_rescue = _tool_safety_rescue(
        customer_message=
            customer_message,
        state=state,
        property_context=
            property_context,
    )

    if safety_rescue:
        return safety_rescue

    raise BrainRuntimeError(
        first_error
        or "brain_plan_invalid"
    )


def _fast_local_known_areas(
    tenant: dict[str, Any],
) -> list[str]:
    """
    Read real active inventory areas so local fast-path extraction does not
    rely on a hard-coded Dubai area list.
    """
    try:
        with tenant_conn(
            tenant
        ) as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT area
                FROM properties
                WHERE status='ACTIVE'
                  AND area IS NOT NULL
                  AND btrim(area) <> ''
                ORDER BY area
                LIMIT 300
                """
            ).fetchall()

        return [
            str(
                row[
                    "area"
                ]
            ).strip()
            for row in rows
            if row.get(
                "area"
            )
        ]

    except Exception:
        return []


def _fast_local_area_from_text(
    tenant: dict[str, Any],
    customer_message: str,
) -> str | None:
    """Prefer the customer's latest mentioned area, never the longest area.

    Example: 'I don't want Dubai Marina anymore. Show me JVC' -> JVC.
    Don't interpret substrings inside unrelated words as area names.
    """
    text = re.sub(r"\s+", " ", str(customer_message or "").strip().lower())
    if not text:
        return None
    mentions = []
    for area in _fast_local_known_areas(tenant):
        normalized = re.sub(r"\s+", " ", area.strip().lower())
        if not normalized:
            continue
        pattern = rf"(?<![\w]){re.escape(normalized)}(?![\w])"
        for match in re.finditer(pattern, text):
            mentions.append((match.start(), match.end(), area))
    if not mentions:
        # Common Dubai shorthand is not necessarily identical to inventory area.
        # Only resolve against an exact known Dubai Marina area.
        if re.search(r"(?<!\w)marina(?!\w)", text):
            candidates = [a for a in _fast_local_known_areas(tenant)
                          if a.strip().lower() == "dubai marina"]
            if candidates:
                return candidates[0]
        # Recover a single mistyped area token only when it points clearly to
        # one active-inventory area. Ambiguous near-matches go to the Brain.
        ignored = set(REAL_ESTATE_WORDS) | {
            "looking", "want", "need", "with", "from", "under", "around",
            "show", "find", "search", "please", "near", "for", "the", "and",
        }
        tokens = [word for word in re.findall(r"[a-z]+", text)
                  if len(word) >= 5 and word not in ignored]
        fuzzy_matches: list[tuple[float, str]] = []
        # Multi-word phrase fuzzy match (e.g. STT "business way" -> "Business Bay")
        words = re.findall(r"[a-z]+", text)
        for area in _fast_local_known_areas(tenant):
            area_norm = re.sub(r"\s+", " ", area.strip().lower())
            area_w = area_norm.split()
            if len(area_w) >= 2 and len(words) >= len(area_w):
                n = len(area_w)
                for i in range(len(words) - n + 1):
                    cand = " ".join(words[i:i + n])
                    score = SequenceMatcher(None, cand, area_norm).ratio()
                    if score >= 0.82:
                        fuzzy_matches.append((score, area))
        for area in _fast_local_known_areas(tenant):
            area_words = re.findall(r"[a-z]+", area.lower())
            for token in tokens:
                for area_word in area_words:
                    if abs(len(token) - len(area_word)) > 2:
                        continue
                    score = SequenceMatcher(None, token, area_word).ratio()
                    if score >= 0.86:
                        fuzzy_matches.append((score, area))
        fuzzy_matches.sort(key=lambda item: item[0], reverse=True)
        if fuzzy_matches:
            best_score = fuzzy_matches[0][0]
            best_areas = list(dict.fromkeys(
                area for score, area in fuzzy_matches
                if best_score - score < 0.04
            ))
            if len(best_areas) == 1:
                return best_areas[0]
        return None
    # Last mentioned area is the proposed destination in common correction
    # constructs: "not Marina, JVC instead", "switch from A to B".
    mentions.sort(key=lambda item: (item[0], item[1]))
    # 'JVC instead of Dubai Marina' puts the wanted area BEFORE the old one.
    if len(mentions) > 1 and re.search(r"\binstead of\b", text):
        marker = text.find("instead of")
        before = [m for m in mentions if m[0] < marker]
        if before:
            return before[-1][2]
    return mentions[-1][2]


def _fast_local_property_type_from_text(
    customer_message: str,
) -> str | None:
    text = str(
        customer_message
        or ""
    ).lower()

    aliases = (
        (
            "apartment",
            (
                "apartment",
                "apartments",
                "flat",
                "flats",
            ),
        ),
        (
            "villa",
            (
                "villa",
                "villas",
            ),
        ),
        (
            "townhouse",
            (
                "townhouse",
                "town house",
                "townhouses",
            ),
        ),
        (
            "penthouse",
            (
                "penthouse",
                "penthouses",
            ),
        ),
        (
            "studio",
            (
                "studio",
                "studios",
            ),
        ),
        (
            "office",
            (
                "office",
                "offices",
            ),
        ),
    )

    mentions: list[tuple[int, str]] = []
    for canonical, values in aliases:
        for value in values:
            for match in re.finditer(rf"\b{re.escape(value)}\b", text):
                prefix = text[max(0, match.start() - 40):match.start()]
                if re.search(
                    r"\b(?:not|don't|dont|no longer|instead of|rather than)\s+"
                    r"(?:(?:want|need|looking for)\s+)?(?:a|an|the\s+)?$",
                    prefix,
                ):
                    continue
                mentions.append((match.start(), canonical))
    if not mentions:
        return None
    # In corrections, the latest affirmed type is the customer's current
    # preference (for example, "not a townhouse, an apartment").
    return max(mentions, key=lambda item: item[0])[1]


def _fast_local_purpose_from_text(customer_message: str) -> str | None:
    """Recognize clearly expressed buying/renting intentions; AI handles ambiguity.

    Avoid selecting RENT from a negated phrase such as 'not renting, buying'.
    This local safeguard does not replace the configured AI planner.
    """
    text = str(customer_message or "").strip().lower()
    sale = r"\b(?:buy|buying|buyer|purchase|purchasing|own|ownership|for sale|khareedna|kharidna|kharidni|khareedni)\b"
    rent = r"\b(?:rent|rental|renting|lease|leasing|kiraye|kiraya)\b"
    mentions = []
    for purpose, pattern in (("SALE", sale), ("RENT", rent)):
        for match in re.finditer(pattern, text):
            before = text[max(0, match.start() - 24):match.start()]
            if re.search(r"\b(?:not|don't|dont|no longer|instead of|rather than)\s+(?:(?:looking to|want to|going to)\s+)?$", before):
                continue
            mentions.append((match.start(), purpose))
    if not mentions:
        return None
    # When users correct themselves, their latest affirmative preference wins.
    mentions.sort()
    return mentions[-1][1]


def _fast_local_name_from_text(customer_message: str) -> str | None:
    """Capture an explicit introduction without interpreting emotions as names."""
    text = str(customer_message or "").strip()
    # Explicit 'my name is' is unambiguous; 'I am' needs a name-like candidate.
    pattern = r"\b(?:my name is|i am|i'm)\s+([A-Za-z][A-Za-z'-]*(?:\s+[A-Za-z][A-Za-z'-]*)?)"
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return None
    candidate = match.group(1).strip()
    words = candidate.lower().split()
    excluded = {"looking", "searching", "interested", "want", "trying", "feeling",
                "stressed", "sad", "tired", "upset", "anxious", "happy", "fine",
                "good", "not", "really", "here", "back", "renting", "buying",
                "from", "after", "ready", "wondering", "confused", "overwhelmed",
                "married", "a", "the", "very", "so", "just", "new"}
    if not words or any(w in excluded for w in words):
        return None
    # Reject candidates that are followed by the user's property requirements.
    if len(words) > 1 and words[1] in {"need", "looking", "want"}:
        candidate = candidate.split()[0]
    return candidate.title()


def _explicit_budget_from_text(customer_message: str) -> float | None:
    """Recognize explicit max prices and common informal rental budgets.

    A bare amount is only accepted if its sentence contains property/price context;
    otherwise it may be a phone number, unit size or unrelated quantity.
    """
    text = str(customer_message or "").lower()
    numeric = r"([0-9][0-9,]*(?:\.[0-9]+)?)\s*(million|billion|mn|bn|[km])?\b"
    patterns = [
        r"\b(?:budget|price|cost|amount|within|under|below|up to|upto|maximum|max|around|about|roughly|approximately|limit|not more than|less than)\b[^0-9]{0,35}(?:aed|dhs?|dirhams?)?\s*"+numeric,
        r"\b(?:aed|dhs?|dirhams?)\s*"+numeric+r"(?:\s*(?:per year|annually|yearly|per month|monthly))?",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I)
        if match:
            value = float(match.group(1).replace(",", ""))
            suffix = (match.group(2) or "").lower()
            value *= (
                1000 if suffix == "k" else
                1000000 if suffix in {"m", "million", "mn"} else
                1000000000 if suffix in {"billion", "bn"} else
                1
            )
            if value >= 1000:
                return value
    # 'Rent. Two bedroom, 130k' / 'furnished 2BR rental Marina, 130k'
    if re.search(r"\b(?:rent|rental|buy|sale|property|apartment|villa|budget|bedroom|br)\b", text):
        for match in re.finditer(
            r"\b([0-9]+(?:\.[0-9]+)?)\s*(million|billion|mn|bn|[km])\b",
            text,
        ):
            suffix = match.group(2)
            multiplier = (
                1000 if suffix == "k" else
                1000000 if suffix in {"m", "million", "mn"} else
                1000000000 if suffix in {"billion", "bn"} else
                1
            )
            value = float(match.group(1)) * multiplier
            if value >= 1000:
                return value
    return None


def _search_fields_changed(
    current_state: dict[str, Any],
    updates: dict[str, Any],
) -> bool:
    for field, value in (updates or {}).items():
        if field not in SEARCH_SCOPE_FIELDS:
            continue

        current = current_state.get(field)

        if str(current if current is not None else "").strip().lower() != str(
            value if value is not None else ""
        ).strip().lower():
            return True

    return False



def _plan(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> dict[str, Any]:
    """Guide-led planner: one model decision, with a bounded JSON retry.

    The model interprets customer language; only the backend validates tools.
    Do not use phrase-based routing for greetings, corrections, or searching.
    """
    context = build_tenant_brain_context(tenant, _anonymous_user())
    shown = _last_property_context(tenant, state)

    # A customer answering the immediately preceding budget question is an
    # unambiguous qualification event. Resolve that narrow case from the
    # already-grounded conversation state so a planner formatting failure
    # cannot discard the budget or prevent the required inventory search.
    # The customer-facing answer is still generated by the configured model
    # after the real inventory tool runs.
    explicit_budget = _explicit_budget_from_text(customer_message)
    last_assistant_message = next(
        (
            str(item.get("content") or "").strip().lower()
            for item in reversed(history or [])
            if str(item.get("role") or "").upper() == "ASSISTANT"
        ),
        "",
    )
    budget_was_requested = (
        _system_state(state).get("last_question_field") == "budget_max"
        or (
            re.search(r"\b(budget|monthly|annually|annual|yearly|per year|per month)\b", last_assistant_message)
            and re.search(r"\b(share|tell|provide|what|maximum|max|how much)\b", last_assistant_message)
        )
    )
    contextual_budget = None
    if explicit_budget is None and budget_was_requested:
        contextual_budget = _parse_human_number(customer_message)
        if contextual_budget is not None and contextual_budget > 0:
            previous_budget_question = next(
                (
                    str(item.get("content") or "").strip().lower()
                    for item in reversed(history or [])
                    if str(item.get("role") or "").upper() == "ASSISTANT"
                    and re.search(
                        r"\b(budget|monthly|annually|annual|yearly|per year|per month)\b",
                        str(item.get("content") or "").lower(),
                    )
                ),
                last_assistant_message,
            )
            if (
                str(state.get("purpose") or "").upper() == "RENT"
                and re.search(r"\b(monthly|per month)\b", previous_budget_question)
                and not re.search(r"\b(annual|annually|yearly|per year)\b", previous_budget_question)
            ):
                contextual_budget *= 12
        else:
            contextual_budget = None
    budget_answer = explicit_budget if explicit_budget is not None else contextual_budget
    if (
        budget_answer is not None
        and state.get("budget_max") in (None, "")
        and budget_was_requested
    ):
        budget_answer_state = dict(state)
        budget_answer_state["budget_max"] = budget_answer
        missing = _missing_search_fields(budget_answer_state)
        budget_answer_plan = _normalize_plan({
            "scope": SCOPE_BUSINESS,
            "intent": "property_search",
            "response_language": str(_system_state(state).get("response_language") or "customer language"),
            "memory": {"set": {"budget_max": budget_answer}, "clear": []},
            "qualification": {
                "missing_fields": missing,
                "next_question_field": missing[0] if missing else None,
                "ready_for_search": not missing,
            },
            "action": {"name": ACTION_SEARCH if not missing else ACTION_NONE, "arguments": {}},
            "reply": "",
        })
        budget_answer_plan["provider"] = context.provider.provider_name
        budget_answer_plan["model"] = context.provider.model_name
        budget_answer_plan["property_context"] = shown
        logging.getLogger(__name__).info(
            "Brain planner bound customer answer to pending budget question"
        )
        return budget_answer_plan

    # When one message states buying/renting intent plus every required search
    # value, complete the structured search decision from those explicit
    # values. This keeps a planner JSON failure from blocking a fully qualified
    # search. Tool execution still queries tenant inventory and the configured
    # model writes the customer-facing response from those results.
    explicit_purpose = _fast_local_purpose_from_text(customer_message)
    explicit_area = _fast_local_area_from_text(tenant, customer_message)
    explicit_bedrooms = _explicit_bedrooms_from_text(customer_message)
    explicit_property_type = _fast_local_property_type_from_text(customer_message)
    explicit_search_state = dict(state)
    if explicit_purpose:
        explicit_search_state["purpose"] = explicit_purpose
    if explicit_area:
        explicit_search_state["area"] = explicit_area
    if explicit_bedrooms is not None:
        explicit_search_state["bedrooms"] = explicit_bedrooms
    if explicit_budget is not None:
        explicit_search_state["budget_max"] = explicit_budget
    elif (
        explicit_purpose
        and str(state.get("purpose") or "").upper() in {"RENT", "SALE"}
        and explicit_purpose != str(state.get("purpose") or "").upper()
    ):
        # Rent and purchase budgets have different meanings; do not carry an
        # old budget across a purpose change.
        explicit_search_state.pop("budget_max", None)
    if (
        explicit_purpose
        and not _missing_search_fields(explicit_search_state)
    ):
        explicit_memory = {
            field: explicit_search_state[field]
            for field in (*REQUIRED_SEARCH_FIELDS, "property_type")
            if field in explicit_search_state and explicit_search_state[field] not in (None, "")
        }
        if explicit_property_type:
            explicit_memory["property_type"] = explicit_property_type
        explicit_memory_clear = []
        if explicit_area and explicit_area != state.get("area"):
            explicit_memory_clear.extend(("building", "community"))
        complete_search_plan = _normalize_plan({
            "scope": SCOPE_BUSINESS,
            "intent": "property_search",
            "response_language": str(_system_state(state).get("response_language") or "customer language"),
            "memory": {"set": explicit_memory, "clear": explicit_memory_clear},
            "qualification": {
                "missing_fields": [],
                "next_question_field": None,
                "ready_for_search": True,
            },
            "action": {"name": ACTION_SEARCH, "arguments": {}},
            "reply": "",
        })
        complete_search_plan["provider"] = context.provider.provider_name
        complete_search_plan["model"] = context.provider.model_name
        complete_search_plan["property_context"] = shown
        logging.getLogger(__name__).info(
            "Brain planner resolved complete explicit property-search criteria"
        )
        return complete_search_plan

    actions = sorted(ALLOWED_ACTIONS)
    prompt = guide_prompt() + """
You are replying as the current tenant's AI business assistant. Follow the shared
Guide. Interpret the LATEST message with saved memory, verified listings and
recent dialogue. Infer implied meaning, not keywords. Preserve unchanged
requirements. Distinguish answers, corrections, new requests and social talk.

IMPORTANT:
- Greetings or normal social talk: GENERAL_CONVERSATION, NONE, natural reply.
- Continue the existing conversation naturally. Greet only when the customer greets
  in this turn; do not restart with "Hi {name}" on every qualification turn.
- Acknowledge short answers in context and move the conversation forward. Avoid
  repeating the customer's full request or using the same stock opening each turn.
- No forced questionnaire. Ask ONE useful question only if truly necessary.
- If customer supplies enough information, propose an authorized tool action.
- For 'it', 'its pictures', 'the second one', use the verified shortlist.
- Never claim tool success or property facts in the reply until tool executes.
- 'memory.set' contains changed/confirmed values ONLY. Do not erase other data.
- When a customer corrects a location/budget, preserve unrelated fields.
- IMPORTANT: When a specific area is supplied, put it in memory.set.area even
  if the customer already stated the intention to rent or buy earlier.
- Do NOT search until purpose, area, bedrooms (including BHK), and maximum
  budget are all known. Ask one question for the first missing field in that
  order. Search the tenant's real inventory once all four are available.
- Never guess a bedroom count or property type. Use only what the customer
  stated; if bedroom count is missing, ask for it before searching.
- If the customer asks to view, visit, book, or schedule the focused property,
  continue the viewing request. Do not answer with property details again.
- When the customer explicitly asks to show/list available properties and all
  four values are already in memory or the latest message, choose
  SEARCH_PROPERTIES now. A previous zero-result answer or offer to explore
  alternatives does not override a fresh explicit search request.
- Never repeat a generic question for details already provided by the customer.
- Reply must be short, polite and in the customer's preferred language.

Return exactly ONE complete JSON object. No markdown and no reasoning text:
{
  "scope":"BUSINESS|GENERAL_CONVERSATION|GENERAL_UTILITY|OUT_OF_SCOPE",
  "intent":"brief semantic summary",
  "response_language":"customer language",
  "memory":{"set":{},"clear":[]},
  "qualification":{"next_question_field":null},
  "action":{"name":"NONE","arguments":{}},
  "reply":"one natural reply if action is NONE; otherwise empty"
}
""" + "\nALLOWED ACTIONS: " + ", ".join(actions) + "\nCONTEXT: " + json.dumps({
        "tenant_business_name": str(tenant.get("business_name") or tenant.get("name") or "Business"),
        "industry": tenant.get("industry_code") or "general",
        "channel": "website",
        "memory": _json_safe(state),
        "history": _history_for_prompt(history)[-5:],
        "verified_previous_properties": _numbered_property_context(shown),
        "customer_message": customer_message,
    }, ensure_ascii=False, default=str)
    retryable_codes = {
        "model_output_empty",
        "provider_request_rejected",
        "provider_response_incomplete",
        "provider_response_invalid",
        "provider_timeout",
    }
    planner_error: AIProviderError | None = None
    data = None
    try:
        # 128 output tokens truncated JSON decisions in the older build.
        # 512 gives the model enough room for fields plus a short reply.
        raw = context.provider.generate(prompt, structured=True, max_tokens=512, temperature=0.08)
        data = _safe_json_object(raw)
        if not data:
            # A small bounded retry avoids repeatedly running long Qwen turns.
            raw = context.provider.generate(
                prompt + "\nVALIDATION RETRY: return a complete JSON object with all required keys.",
                structured=True, max_tokens=512, temperature=0,
            )
            data = _safe_json_object(raw)
    except AIProviderError as exc:
        planner_error = exc

    if not data:
        if planner_error and planner_error.code not in retryable_codes:
            raise BrainRuntimeError(
                f"brain_provider_unavailable:{planner_error.code}"
            ) from planner_error
        logging.getLogger(__name__).warning(
            "Brain planner %s; retrying once with a compact model prompt",
            planner_error.code if planner_error else "returned invalid JSON",
        )
        recovery_prompt = _planner_recovery_prompt(
            tenant=tenant,
            state=state,
            customer_message=customer_message,
            property_context=shown,
            history=history,
        )
        try:
            recovery_raw = context.provider.generate(
                recovery_prompt,
                structured=False,
                max_tokens=384,
                temperature=0.20,
            )
        except AIProviderError as retry_exc:
            raise BrainRuntimeError(
                f"brain_provider_unavailable:{retry_exc.code}"
            ) from retry_exc
        data = _safe_json_object(recovery_raw)
        if not data:
            error = BrainRuntimeError("guide_planner_invalid_json")
            if planner_error:
                raise error from planner_error
            raise error

    plan = _normalize_plan(data)
    if (
        plan.get("action_name") == ACTION_NONE
        and _looks_like_internal_reply(plan.get("reply", ""))
    ):
        retry_prompt = (
            prompt
            + "\n\nRETRY: The reply field must contain only a short message addressed to the customer. "
            "Do not narrate your analysis, restate the prompt, or refer to the customer in third person. "
            "Return the same JSON schema and choose the action from the guide."
        )
        try:
            retry_raw = context.provider.generate(
                retry_prompt,
                structured=True,
                max_tokens=320,
                temperature=0.15,
            )
        except AIProviderError as exc:
            raise BrainRuntimeError(f"brain_provider_unavailable:{exc.code}") from exc
        retry_data = _safe_json_object(retry_raw)
        if retry_data:
            plan = _normalize_plan(retry_data)
        if (
            not retry_data
            or (
                plan.get("action_name") == ACTION_NONE
                and _looks_like_internal_reply(plan.get("reply", ""))
            )
        ):
            raise BrainRuntimeError("brain_customer_reply_invalid")

    # Preserve high-confidence facts even when the planner repeats a
    # qualification question instead of writing the corresponding memory.
    planner_intent = str(plan.get("intent") or "").strip().lower().replace(" ", "_")
    explicit_budget = _explicit_budget_from_text(customer_message)
    search_requirements_already_known = all(
        state.get(field) not in (None, "")
        for field in ("purpose", "area", "bedrooms")
    )
    is_search_turn = (
        plan.get("scope") == SCOPE_BUSINESS
        and plan.get("action_name") in {ACTION_SEARCH, ACTION_NONE}
        and (
            plan.get("action_name") == ACTION_SEARCH
            or "search" in planner_intent
            or bool((plan.get("qualification") or {}).get("next_question_field"))
            # The customer may answer the final qualification question in
            # ordinary language. Apply an explicit budget when the existing
            # memory already identifies a property search, even if the model
            # omits the search intent or next-question field this turn.
            or (explicit_budget is not None and search_requirements_already_known)
        )
    )
    explicit_purpose = _fast_local_purpose_from_text(customer_message) if is_search_turn else None
    explicit_bedrooms = _explicit_bedrooms_from_text(customer_message) if is_search_turn else None
    explicit_budget = explicit_budget if is_search_turn else None
    explicit_property_type = (
        _fast_local_property_type_from_text(customer_message)
        if is_search_turn else None
    )
    if (explicit_purpose or explicit_bedrooms is not None or explicit_budget is not None
            or explicit_property_type):
        memory_set = dict(plan.get("memory_set") or {})
        memory_clear = list(plan.get("memory_clear") or [])
        if explicit_purpose:
            memory_set["purpose"] = explicit_purpose
        if explicit_bedrooms is not None:
            memory_set["bedrooms"] = explicit_bedrooms
        if explicit_budget is not None:
            memory_set["budget_max"] = explicit_budget
        if explicit_property_type:
            memory_set["property_type"] = explicit_property_type
        if (
            explicit_purpose
            and str(state.get("purpose") or "").upper() in {"RENT", "SALE"}
            and explicit_purpose != str(state.get("purpose") or "").upper()
            and explicit_budget is None
        ):
            memory_clear.extend(("budget_min", "budget_max"))
            memory_set.pop("budget_max", None)
            memory_set.pop("budget_min", None)
        plan["memory_set"] = memory_set
        plan["memory_clear"] = list(dict.fromkeys(memory_clear))

    plan = _bind_short_answer_from_context(
        plan=plan,
        current_state=state,
        customer_message=customer_message,
        history=history,
    )

    bound_field = plan.pop("_bound_short_answer_field", None)
    # Keep the planner from converting an unstated room count/type into saved
    # customer memory. Explicit values and grounded short answers above remain
    # authoritative; previously saved values are preserved by omission.
    memory_set = dict(plan.get("memory_set") or {})
    memory_clear = list(plan.get("memory_clear") or [])
    if explicit_bedrooms is None and bound_field != "bedrooms":
        memory_set.pop("bedrooms", None)
        memory_clear = [field for field in memory_clear if field != "bedrooms"]
    if explicit_property_type is None and bound_field != "property_type":
        memory_set.pop("property_type", None)
        memory_clear = [field for field in memory_clear if field != "property_type"]
    plan["memory_set"] = memory_set
    plan["memory_clear"] = memory_clear

    changed_search_field = any(
        field in plan.get("memory_set", {})
        or field in plan.get("memory_clear", [])
        for field in (*REQUIRED_SEARCH_FIELDS, "property_type")
    )
    if (
        plan.get("scope") == SCOPE_BUSINESS
        and plan.get("action_name") in {ACTION_SEARCH, ACTION_NONE}
        and (bound_field or changed_search_field)
    ):
        qualification_state = apply_memory_plan(
            state,
            plan.get("memory_set") or {},
            plan.get("memory_clear") or [],
        )
        missing = _missing_search_fields(qualification_state)
        plan["scope"] = SCOPE_BUSINESS
        plan["intent"] = "property_search"
        plan["qualification"] = {
            "missing_fields": missing,
            "next_question_field": missing[0] if missing else None,
            "ready_for_search": not missing,
        }
        if missing:
            plan["action_name"] = ACTION_NONE
            plan["reply"] = ""
        else:
            plan["action_name"] = ACTION_SEARCH
            plan["reply"] = ""

    plan["provider"] = context.provider.provider_name
    plan["model"] = context.provider.model_name
    plan["property_context"] = shown
    plan = _resolve_grounded_property_reference(
        plan=plan, customer_message=customer_message,
        current_state=state, property_context=shown,
    )
    plan = _repair_grounded_followup_action(
        context=context,
        plan=plan,
        customer_message=customer_message,
        property_context=shown,
        current_state=state,
    )
    if _needs_property_selection(plan=plan, property_context=shown):
        plan["pending_action"] = plan.get("action_name")
        plan["action_name"] = ACTION_NONE
        plan["reply"] = ""
    return plan


def _select_property(
    tenant: dict[str, Any],
    state: dict[str, Any],
    arguments: dict[str, Any],
) -> dict[str, Any] | None:
    context = _last_property_context(
        tenant,
        state,
    )

    focused_id = str(
        _system_state(
            state
        ).get(
            "focused_property_id"
        )
        or ""
    ).strip()

    return _select_from_context(
        context,
        arguments,
        focused_property_id=
            focused_id,
    )


def _property_details_tool(
    tenant: dict[str, Any],
    state: dict[str, Any],
    arguments: dict[str, Any],
) -> dict[str, Any]:
    context = _last_property_context(
        tenant,
        state,
    )

    if (
        _normalize_selection_mode(
            arguments.get(
                "selection"
            )
        )
        == "ALL"
    ):
        return {
            "tool":
                "inventory.property_details",

            "version":
                RUNTIME_VERSION,

            "found":
                bool(
                    context
                ),

            "selection":
                "ALL",

            "count":
                len(
                    context
                ),

            "properties":
                context,
        }

    item = _select_property(
        tenant,
        state,
        arguments,
    )

    if not item:
        return {
            "tool":
                "inventory.property_details",

            "version":
                RUNTIME_VERSION,

            "found":
                False,

            "needs_selection":
                len(
                    context
                ) > 1,

            "options": [
                {
                    "index": index + 1,
                    "id": option.get("id"),
                    "reference_number": option.get("reference_number"),
                    "title": option.get("title"),
                }
                for index, option in enumerate(
                    context
                )
            ],

            "property":
                None,
        }

    return {
        "tool":
            "inventory.property_details",

        "version":
            RUNTIME_VERSION,

        "found":
            True,

        "property":
            item,
    }


def _media_tool(
    tenant: dict[str, Any],
    state: dict[str, Any],
    arguments: dict[str, Any],
) -> dict[str, Any]:
    context = _last_property_context(
        tenant,
        state,
    )

    selection = _normalize_selection_mode(
        arguments.get(
            "selection"
        )
    )

    media_type = str(
        arguments.get(
            "media_type"
        )
        or ""
    ).strip().upper()

    if media_type not in {
        "IMAGE",
        "VIDEO",
        "FLOORPLAN",
        "BROCHURE",
        "PDF",
        "VIRTUAL_TOUR",
    }:
        media_type = None

    if selection == "ALL":
        ids = [
            str(item["id"])
            for item in context
            if item.get("id")
        ]

        return website_media.fetch_property_media(
            tenant,
            ids,
            media_type=
                media_type,
        )

    item = _select_property(
        tenant,
        state,
        arguments,
    )

    if not item:
        return {
            "tool":
                website_media.TOOL_NAME,

            "version":
                website_media.TOOL_VERSION,

            "source":
                "property_media",

            "filters":
                {},

            "needs_selection":
                len(
                    context
                ) > 1,

            "options": [
                {
                    "index": index + 1,
                    "id": option.get("id"),
                    "reference_number": option.get("reference_number"),
                    "title": option.get("title"),
                }
                for index, option in enumerate(
                    context
                )
            ],

            "total_count":
                0,

            "returned_count":
                0,

            "properties":
                [],

            "media_count":
                0,
        }

    return website_media.fetch_property_media(
        tenant,
        [
            str(
                item[
                    "id"
                ]
            )
        ],
        media_type=
            media_type,
    )


def _location_tool(
    tenant: dict[str, Any],
    state: dict[str, Any],
    arguments: dict[str, Any],
) -> dict[str, Any]:
    explicit_property_id = str(
        arguments.get("property_id")
        or ""
    ).strip()

    explicit_reference = str(
        arguments.get("reference_number")
        or ""
    ).strip()

    if (
        explicit_property_id
        or explicit_reference
    ):
        selected = _select_property(
            tenant,
            state,
            arguments,
        )

        if not selected:
            return {
                "tool": website_location.TOOL_NAME,
                "version": website_location.TOOL_VERSION,
                "property": None,
                "error": (
                    "The selected property could not be found "
                    "in the grounded conversation context."
                ),
            }

        try:
            return website_location.fetch_property_location(
                tenant,
                str(selected["id"]),
            )

        except website_location.PropertyLocationError as exc:
            return {
                "tool": website_location.TOOL_NAME,
                "version": website_location.TOOL_VERSION,
                "property": None,
                "error": str(exc),
            }

    context = _last_property_context(
        tenant,
        state,
    )

    # Carry the already selected media/details property into location requests.
    # Also honor an ordinal even when the model omitted selection arguments.
    selected = _select_property(tenant, state, arguments)
    if selected:
        try:
            return website_location.fetch_property_location(tenant, str(selected["id"]))
        except website_location.PropertyLocationError as exc:
            return {"tool": website_location.TOOL_NAME,
                    "version": website_location.TOOL_VERSION,
                    "property": None, "error": str(exc)}

    if len(context) == 1:
        try:
            return website_location.fetch_property_location(
                tenant,
                str(
                    context[0]["id"]
                ),
            )

        except website_location.PropertyLocationError as exc:
            return {
                "tool": website_location.TOOL_NAME,
                "version": website_location.TOOL_VERSION,
                "property": None,
                "error": str(exc),
            }

    if len(context) > 1:
        return website_location.fetch_properties_locations(
            tenant,
            [
                str(item["id"])
                for item in context
                if item.get("id")
            ],
        )

    return {
        "tool": website_location.TOOL_NAME,
        "version": website_location.TOOL_VERSION,
        "properties": [],
        "count": 0,
        "error": (
            "There is no grounded property in the current conversation "
            "to show on the map."
        ),
    }



def _tool_result_for_prompt(
    action_name: str,
    result: dict[str, Any] | None,
) -> Any:
    if not result:
        return None

    safe = _json_safe(
        result
    )

    if action_name == ACTION_SEARCH:
        properties = []

        for item in (
            safe.get(
                "properties"
            )
            or []
        ):
            copy = dict(
                item
            )

            # Search remains text/value-first.
            copy.pop(
                "media",
                None,
            )
            copy.pop(
                "primary_image_url",
                None,
            )

            properties.append(
                copy
            )

        safe[
            "properties"
        ] = properties

    return safe


def _response_prompt(
    *,
    tenant: dict[str, Any],
    plan: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    tool_result: dict[str, Any] | None,
    history: list[dict[str, Any]] | None = None,
) -> str:
    business_name = str(
        tenant.get(
            "business_name"
        )
        or tenant.get(
            "name"
        )
        or "this business"
    )

    industry = str(
        tenant.get(
            "industry_code"
        )
        or "general"
    )

    return guide_prompt() + f"""
You are the customer-facing AgentOS Brain for {business_name}.
Industry: {industry}.

    The model selected the action; any tool result below came from the
    tenant-scoped backend. When the action is NONE, write the next customer
    response using the Guide and the qualification context.

CUSTOMER MESSAGE:
{customer_message}

RECENT CONVERSATION:
{json.dumps(_history_for_prompt(history or [])[-6:], ensure_ascii=False, default=str)}

RESPONSE LANGUAGE/STYLE:
{plan["response_language"]}

SEMANTIC INTENT:
{plan["intent"]}

CURRENT MEMORY:
{json.dumps(
    state,
    ensure_ascii=False,
    default=str,
)}

ACTION:
{plan["action_name"]}

PENDING ACTION, IF CUSTOMER CLARIFICATION IS NEEDED:
{plan.get("pending_action") or "none"}

QUALIFICATION CONTEXT:
{json.dumps(plan.get("qualification") or {}, ensure_ascii=False)}

POST-ACTION OUTCOME:
{json.dumps(plan.get("post_action_outcome") or {}, ensure_ascii=False)}

VERIFIED PREVIOUSLY SHOWN PROPERTIES:
{json.dumps(_numbered_property_context(_last_property_context(tenant, state)), ensure_ascii=False, default=str)}

REAL TOOL RESULT:
{json.dumps(
    _tool_result_for_prompt(
        plan["action_name"],
        tool_result,
    ),
    ensure_ascii=False,
    default=str,
)}

Write the natural customer-facing response.

STRICT RULES:
- Respond in the customer's requested/latest language/style:
  English, Arabic, Urdu script, Roman Urdu, French, Chinese, etc.
- Roman Urdu must remain Roman Urdu, not Urdu script.
- Sound like a helpful, thoughtful human customer-support professional.
- Acknowledge the latest request or change naturally; avoid repeated qualification questions.
- Continue from the recent conversation. Greet the customer only if they greeted you in this turn;
  do not repeat a greeting or recap details they already gave.
- For a short answer to your question, acknowledge it briefly and take the next useful step.
- Avoid stock openings and filler such as repeating "I see you're looking for" or "That way".
- When a customer expresses an emotion or pauses, respond empathetically rather than selling.
- The user's words can contain several requirements; remember all of them.
- Never imply an appointment is booked until the verified booking tool confirms it.
- A saved viewing request is pending follow-up, not a confirmed appointment.
  If it is already saved, do not ask the customer again whether to schedule it.
- Do not expose tool names, JSON, IDs, internal state or implementation.
- Never invent property facts, inventory, prices, media, CRM result or weather.
- All customer-facing prose must be written by you. Do not copy a response template
  from code or expose internal state.
- If ACTION is NONE because a search requirement is missing, ask only for the next
  missing requirement. Do not repeat fields already present in CURRENT MEMORY.
- If POST-ACTION OUTCOME shows a saved VIEWING request, close that request
  professionally: acknowledge it is pending team follow-up, never imply the
  appointment is confirmed, and do not restart property search or ask again for
  a phone number or whether to schedule. Use the saved contact when available.
- If CURRENT MEMORY._system has closing_stage COMPLETE and closing_reason VIEWING,
  treat the viewing request as already submitted. Do not reopen the listing or
  ask the customer to schedule it again.
- VOICE CALL CHANNEL RULE (when CURRENT MEMORY.browser_voice_test is true or this is a voice call):
  Keep replies warm, natural, and concise (1-2 short spoken sentences max, no bullet lists or markdown).
  NEVER say "Here are the photos" or ask "Would you like to see photos?" on a voice call; instead offer to send photos on WhatsApp or schedule a viewing.
  If the customer interrupts, asks a side question, or answers out of order, address their latest point naturally while keeping saved criteria intact.
- SEARCH_PROPERTIES:
  summarize real matching options in text only.
  Do NOT show/offer images unless the customer asked for media.
  Ask at most ONE logical next question.
  Do NOT immediately ask for phone after first value delivery.
- GET_PROPERTY_DETAILS:
  answer only from the real property result.
  If the tool result contains several grounded properties, answer the
  customer's actual question across those properties instead of restarting
  qualification. Compare/rank using only grounded fields such as price,
  bedrooms, bathrooms, furnishing, size, building and community.
  Do not merely repeat the whole list unless the customer asked to list or
  compare all.
- GET_PROPERTY_MEDIA:
  briefly say the available property media is shown below.
  Do not paste raw file URLs in prose.
- GET_PROPERTY_LOCATION:
  say the exact stored property location is shown on the map below.
  Do not invent an address; use only stored coordinates/location fields.
- WEATHER:
  answer only from current tool result.
  You may naturally connect back to property/viewing context if useful,
  but do not force it.
- CREATE_OR_LINK_LEAD:
  naturally acknowledge the contact/next step.
- If a tool could not find what was needed, explain naturally and ask one
  useful next question.
- Keep normal chat concise, usually 1-3 short sentences.
- No <think> content.

Return ONLY JSON:
{{
  "reply": "customer-facing response"
}}
""".strip()



def _generate_tool_reply(
    *,
    tenant: dict[str, Any],
    plan: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    tool_result: dict[str, Any] | None,
    history: list[dict[str, Any]] | None = None,
) -> str:
    action_name = plan.get(
        "action_name"
    )

    context = build_tenant_brain_context(
        tenant,
        _anonymous_user(),
    )

    prompt = _response_prompt(
        tenant=tenant,
        plan=plan,
        state=state,
        customer_message=
            customer_message,
        tool_result=
            tool_result,
        history=history,
    )

    def generate_candidate(
        extra_instruction: str = "",
        *,
        structured: bool = True,
    ) -> str:
        raw = context.provider.generate(
            prompt + extra_instruction,
            structured=structured,
            max_tokens=220,
            temperature=0.30,
        )
        payload = _safe_json_object(raw)
        return _clean_reply(payload.get("reply") if payload else raw)

    def recover_with_model(instruction: str) -> str:
        business_name = str(tenant.get("business_name") or tenant.get("name") or "this business")
        response_language = str(plan.get("response_language") or "the customer's language")
        intent = str(plan.get("intent") or "")
        memory_json = json.dumps(_json_safe(state), ensure_ascii=False, default=str)
        qualification_json = json.dumps(plan.get("qualification") or {}, ensure_ascii=False)
        outcome_json = json.dumps(plan.get("post_action_outcome") or {}, ensure_ascii=False)
        tool_json = json.dumps(
            _tool_result_for_prompt(action_name, tool_result),
            ensure_ascii=False,
            default=str,
        )
        compact_prompt = guide_prompt() + f"""
You are replying to a customer for {business_name}.
Write one concise customer-facing response from the latest message, saved
memory, action, and verified tool result. Do not invent property facts or claim
an action succeeded unless the result confirms it.

LATEST CUSTOMER MESSAGE:
{customer_message}

LANGUAGE: {response_language}
INTENT: {intent}
CURRENT MEMORY: {memory_json}
RECENT CONVERSATION: {json.dumps(_history_for_prompt(history or [])[-6:], ensure_ascii=False, default=str)}
ACTION: {action_name or ACTION_NONE}
QUALIFICATION: {qualification_json}
POST-ACTION OUTCOME: {outcome_json}
VERIFIED TOOL RESULT: {tool_json}

{instruction}

Return only the customer-facing response as plain text. No JSON, analysis, or template.
""".strip()
        raw = context.provider.generate(
            compact_prompt,
            structured=False,
            max_tokens=180,
            temperature=0.25,
        )
        payload = _safe_json_object(raw)
        return _clean_reply(payload.get("reply") if payload else raw)

    try:
        reply = generate_candidate()
    except AIProviderError as exc:
        # Some local models occasionally return no final text in constrained
        # JSON mode. Ask the same configured model once for plain text; this is
        # still model-authored customer prose, with no canned response path.
        repeat_limit_abort = (
            exc.code == "provider_request_rejected"
            and "token repeat limit reached" in str(exc.detail or "").lower()
        )
        retryable_codes = {
            "model_output_empty",
            "provider_request_rejected",
            "provider_response_incomplete",
            "provider_response_invalid",
            "provider_timeout",
        }
        if exc.code not in retryable_codes and not repeat_limit_abort:
            raise BrainRuntimeError(f"brain_response_provider_unavailable:{exc.code}") from exc
        try:
            reply = recover_with_model(
                "RETRY: The previous constrained response failed. Answer the latest "
                "customer request using verified facts and current state."
            )
        except AIProviderError as retry_exc:
            raise BrainRuntimeError(
                f"brain_response_provider_unavailable:{retry_exc.code}"
            ) from retry_exc

    violation = None
    lowered = reply.lower()
    if _looks_like_internal_reply(reply):
        violation = "Write only a concise message to the customer. Do not include analysis."
    elif (
        action_name == ACTION_NONE
        and (plan.get("qualification") or {}).get("next_question_field") == "bedrooms"
        and re.search(r"\b\d+\s*(?:bhk|bedrooms?|beds?)\b", lowered)
    ):
        violation = (
            "Bedroom count is missing from the customer's requirements. Do not guess or "
            "state any bedroom count; ask the customer to provide it."
        )
    elif action_name == ACTION_SEARCH:
        properties = (tool_result or {}).get("properties") or []
        if len(properties) == 1 and any(term in lowered for term in ("several", "multiple", "top options")):
            violation = "The tool returned one property. State that accurately using the tool result."
        elif not properties and any(term in lowered for term in ("i found", "we found")):
            violation = "The tool returned no matching properties. State that accurately using the tool result."
        elif "please wait" in lowered or "searching..." in lowered:
            violation = "The search is complete. Respond using its tool result without asking the customer to wait."
    elif action_name == ACTION_MEDIA:
        media_count = int((tool_result or {}).get("media_count") or 0)
        if media_count > 0 and any(term in lowered for term in ("no media", "don't have", "do not have")):
            violation = "The tool returned media. Respond accurately using the tool result."

    if violation:
        try:
            reply = generate_candidate(
                "\n\nRESPONSE CORRECTION: " + violation
                + " Return only the customer-facing reply, following the Guide and supplied tool result."
            )
        except AIProviderError as exc:
            if exc.code not in {
                "model_output_empty",
                "provider_request_rejected",
                "provider_response_incomplete",
                "provider_response_invalid",
                "provider_timeout",
            }:
                raise BrainRuntimeError(f"brain_response_provider_unavailable:{exc.code}") from exc
            try:
                reply = recover_with_model("RESPONSE CORRECTION: " + violation)
            except AIProviderError as retry_exc:
                raise BrainRuntimeError(
                    f"brain_response_provider_unavailable:{retry_exc.code}"
                ) from retry_exc
        if _looks_like_internal_reply(reply):
            raise BrainRuntimeError("brain_response_invalid")
        if (
            action_name == ACTION_NONE
            and (plan.get("qualification") or {}).get("next_question_field") == "bedrooms"
            and re.search(r"\b\d+\s*(?:bhk|bedrooms?|beds?)\b", reply.lower())
        ):
            raise BrainRuntimeError("brain_response_unsupported_bedroom_count")

    return reply



def _update_system_state(
    state: dict[str, Any],
    *,
    plan: dict[str, Any],
    action_name: str,
    tool_result: dict[str, Any] | None,
) -> dict[str, Any]:
    result = dict(
        state
    )

    system = _system_state(
        result
    )

    system[
        "response_language"
    ] = plan[
        "response_language"
    ]

    system[
        "scope"
    ] = plan[
        "scope"
    ]

    system[
        "last_intent"
    ] = plan[
        "intent"
    ]

    system[
        "last_action"
    ] = action_name

    if plan.get("_search_transition"):
        system.pop("focused_property_id", None)
        system["last_shown_property_ids"] = []
        system["last_search_count"] = 0
        system["conversation_stage"] = "SEARCH_UPDATED"

    qualification = (
        plan.get(
            "qualification"
        )
        or {}
    )

    system[
        "last_question_field"
    ] = (
        qualification.get(
            "next_question_field"
        )
        if action_name == ACTION_NONE
        else None
    )

    if action_name == ACTION_SEARCH:
        properties = (
            (tool_result or {}).get(
                "properties"
            )
            or []
        )

        system[
            "last_search_count"
        ] = int(
            (tool_result or {}).get(
                "returned_count"
            )
            or 0
        )

        system[
            "last_shown_property_ids"
        ] = [
            str(
                item.get(
                    "id"
                )
            )
            for item in properties
            if item.get(
                "id"
            )
        ]

        shown_ids = (
            system.get(
                "last_shown_property_ids"
            )
            or []
        )

        if len(
            shown_ids
        ) == 1:
            system[
                "focused_property_id"
            ] = shown_ids[
                0
            ]

        else:
            system.pop(
                "focused_property_id",
                None,
            )

        system[
            "conversation_stage"
        ] = "VALUE_PROVIDED"

    elif action_name in {
        ACTION_DETAILS,
        ACTION_MEDIA,
        ACTION_LOCATION,
    }:
        focused_id = None

        if isinstance(
            tool_result,
            dict,
        ):
            item = tool_result.get(
                "property"
            )

            if isinstance(
                item,
                dict,
            ) and item.get(
                "id"
            ):
                focused_id = str(
                    item[
                        "id"
                    ]
                )

            properties = tool_result.get(
                "properties"
            )

            if (
                focused_id is None
                and isinstance(
                    properties,
                    list,
                )
                and len(
                    properties
                ) == 1
                and isinstance(
                    properties[0],
                    dict,
                )
                and properties[0].get(
                    "id"
                )
            ):
                focused_id = str(
                    properties[0][
                        "id"
                    ]
                )

        if focused_id:
            system[
                "focused_property_id"
            ] = focused_id

        system[
            "conversation_stage"
        ] = (
            "MEDIA_SHARED"
            if action_name == ACTION_MEDIA
            else (
                "LOCATION_SHARED"
                if action_name == ACTION_LOCATION
                else "DETAILS_PROVIDED"
            )
        )

    elif action_name == ACTION_LEAD:
        system[
            "conversation_stage"
        ] = "LEAD_LINKED"

    result[
        "_system"
    ] = system

    return result



def run_turn(
    *,
    tenant: dict[str, Any],
    session: dict[str, Any],
    current_state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> dict[str, Any]:
    """
    Brain-first AgentOS loop.

    LLM:
      understand -> memory delta -> scope -> tool selection -> conversation

    Deterministic code:
      validate memory -> execute real tool -> tenant DB/CRM/media/weather
    """

    started_at = time.perf_counter()
    trace_id, trace_started = new_trace()
    trace(trace_id, "RECEIVED", tenant=str(tenant.get("slug") or tenant.get("id") or "unknown"),
          history_count=len(history))
    try:
        guide_chars = len(get_shared_guide())
        trace(trace_id, "GUIDE_LOADED", guide_chars=guide_chars)
    except Exception:
        trace(trace_id, "GUIDE_ERROR", status="missing_or_invalid")
        raise
    trace(trace_id, "CONTEXT_READY", history_count=len(history),
          memory_keys=len([k for k,v in current_state.items() if v is not None]))

    # The model always makes the conversational decision.
    # Legacy fast intent, static qualification and social response shortcuts
    # are not invoked in guide-first mode.
    planning_started = time.perf_counter()
    try:
        plan = _plan(
            tenant=tenant, state=current_state,
            history=history, customer_message=customer_message,
        )
    except Exception as exc:
        trace(
            trace_id,
            "PLANNING_FAILED",
            reason=str(getattr(exc, "code", "brain_planning_error"))[:80],
            duration_ms=round((time.perf_counter() - planning_started) * 1000),
        )
        raise
    trace(
        trace_id,
        "PLANNING_READY",
        provider=plan.get("provider", ""),
        duration_ms=round((time.perf_counter() - planning_started) * 1000),
    )
    # The closing controller only selects validated follow-up actions (contact
    # confirmation and viewing request persistence). Customer-facing wording
    # is still generated by the configured model below.
    early_closing = website_closing.before_action(current_state, customer_message)

    trace(trace_id, "MODEL_DECISION", provider=plan.get("provider", ""), model=plan.get("model", ""),
          scope=plan.get("scope", ""), action=plan.get("action_name", ""))

    updated_state = apply_memory_plan(
        current_state,
        plan[
            "memory_set"
        ],
        plan[
            "memory_clear"
        ],
    )

    # Ground location to *this tenant's actual inventory areas*. This is entity
    # validation, not an intent classifier: Qwen still decides the action.
    # The small model occasionally proposes SEARCH_PROPERTIES without putting
    # "JBR" in memory.set, otherwise validation silently converts it to NONE.
    if plan.get("scope") == SCOPE_BUSINESS and plan.get("action_name") == ACTION_SEARCH:
        mentioned_area = _fast_local_area_from_text(tenant, customer_message)
        if mentioned_area and mentioned_area != updated_state.get("area"):
            updated_state["area"] = mentioned_area
            plan.setdefault("memory_set", {})["area"] = mentioned_area
            # An area change invalidates building/community filters from old area.
            for field in ("building", "community"):
                if field not in plan.get("memory_set", {}):
                    updated_state.pop(field, None)
                    plan.setdefault("memory_clear", []).append(field)
            trace(trace_id, "AREA_GROUNDED", area=mentioned_area)

    # Ground bedrooms from current turn or recent customer dialogue so answers
    # like "2", "i already told you 2", Arabic "غرفتين", or Urdu "دو بیڈروم"
    # are never lost before search validation.
    if plan.get("scope") == SCOPE_BUSINESS and updated_state.get("bedrooms") is None:
        def _extract_bedrooms_from_text(text_val: str, *, allow_bare_digit: bool = False) -> int | None:
            raw = str(text_val or "").strip()
            low = raw.lower()
            if not low:
                return None
            if re.search(r"\bstudio\b|استوديو|اسٹوڈیو", low):
                return 0
            m = re.search(r"\b([1-9]|1[0-2])\s*(?:bhk|br|bed(?:room)?s?)\b", low)
            if m:
                return int(m.group(1))
            # Arabic bedroom words
            if "غرفتين" in raw or "غرفتان" in raw or "٢ غرف" in raw or "2 غرف" in raw:
                return 2
            if "غرفة واحدة" in raw or "غرفه واحده" in raw or "غرفة نوم واحدة" in raw:
                return 1
            for ar_word, num in (("ثلاث غرف", 3), ("3 غرف", 3), ("٣ غرف", 3), ("أربع غرف", 4), ("اربع غرف", 4), ("4 غرف", 4), ("٤ غرف", 4), ("خمس غرف", 5), ("5 غرف", 5)):
                if ar_word in raw:
                    return num
            # Urdu bedroom words
            for ur_word, num in (("ایک بیڈروم", 1), ("دو بیڈروم", 2), ("تین بیڈروم", 3), ("چار بیڈروم", 4), ("پانچ بیڈروم", 5)):
                if ur_word in raw:
                    return num
            # Contextual short/reminder numeric answer like "2" or "i already told you 2"
            if allow_bare_digit or re.search(r"\b(already|told|tols|said|mentioned)\b", low):
                nums = re.findall(r"\b([0-9]|1[0-2])\b", low)
                if len(nums) == 1 and not re.search(r"\b\d+\s*(?:k|m|aed|dirham|thousand|million)\b", low):
                    return int(nums[0])
            return None

        last_asst = next(
            (str(it.get("content") or "").lower() for it in reversed(history or []) if str(it.get("role") or "").upper() == "ASSISTANT"),
            "",
        )
        asked_beds_prev = bool(re.search(r"\b(bedroom|bedrooms|bhk|beds?)\b|غرف|بیڈروم", last_asst))
        found_beds = _extract_bedrooms_from_text(customer_message, allow_bare_digit=asked_beds_prev)
        if found_beds is None and history:
            # Scan recent customer turns in case bedrooms was answered earlier and dropped
            hist_list = list(history)
            for idx in range(len(hist_list) - 1, -1, -1):
                if str(hist_list[idx].get("role") or "").upper() != "CUSTOMER":
                    continue
                prev_asst = ""
                for j in range(idx - 1, -1, -1):
                    if str(hist_list[j].get("role") or "").upper() == "ASSISTANT":
                        prev_asst = str(hist_list[j].get("content") or "").lower()
                        break
                prev_asked_beds = bool(re.search(r"\b(bedroom|bedrooms|bhk|beds?)\b|غرف|بیڈروم", prev_asst))
                found_beds = _extract_bedrooms_from_text(str(hist_list[idx].get("content") or ""), allow_bare_digit=prev_asked_beds)
                if found_beds is not None:
                    break
        if found_beds is not None:
            updated_state["bedrooms"] = found_beds
            plan.setdefault("memory_set", {})["bedrooms"] = found_beds
            trace(trace_id, "BEDROOMS_GROUNDED", bedrooms=found_beds)

    # Snap fuzzy/phonetic area typos (e.g. STT "Business Way" -> "Business Bay")
    # against the tenant's real inventory areas, and accept suggested areas on "yes/show me".
    if plan.get("scope") == SCOPE_BUSINESS:
        known_areas = _fast_local_known_areas(tenant)
        cur_area = str(updated_state.get("area") or "").strip()
        if cur_area and known_areas:
            exact_lower = {a.strip().lower(): a for a in known_areas}
            if cur_area.lower() not in exact_lower:
                best_area, best_ratio = None, 0.0
                for a in known_areas:
                    ratio = SequenceMatcher(None, cur_area.lower(), a.strip().lower()).ratio()
                    if ratio > best_ratio:
                        best_ratio = ratio
                        best_area = a
                if best_area and best_ratio >= 0.80:
                    updated_state["area"] = best_area
                    plan.setdefault("memory_set", {})["area"] = best_area
                    trace(trace_id, "AREA_FUZZY_SNAPPED", raw=cur_area, matched=best_area)

        # If the assistant just asked about scheduling a viewing and the customer
        # said "yes / yes please / sure", do NOT loop back to GET_PROPERTY_MEDIA.
        last_asst_msg = next(
            (str(it.get("content") or "").lower() for it in reversed(history or []) if str(it.get("role") or "").upper() == "ASSISTANT"),
            "",
        )
        cust_low = re.sub(r"[^a-z0-9\u0600-\u06ff\s]", " ", str(customer_message or "").lower()).strip()
        is_short_yes = bool(re.fullmatch(r"(yes|yes please|yeah|yep|sure|ok|okay|please|go ahead|book it|schedule it|haan|ji|نعم|أجل|ايوه)(\s+please)?", cust_low))
        if is_short_yes and re.search(r"\b(schedule|book|arrange)\b.*\b(viewing|visit|tour)\b", last_asst_msg):
            if plan.get("action_name") == ACTION_MEDIA:
                plan["action_name"] = ACTION_NONE
                plan["direct_reply"] = ""
                trace(trace_id, "VIEWING_LOOP_PREVENTED")
        elif is_short_yes or re.search(r"\b(show me|check|explore|yes.*option|other option)\b", cust_low):
            if re.search(r"\b(instead|nearby|exploring|check out)\b", last_asst_msg):
                for a in known_areas:
                    if a.strip().lower() in last_asst_msg and a.strip().lower() != str(updated_state.get("area") or "").strip().lower():
                        updated_state["area"] = a
                        plan.setdefault("memory_set", {})["area"] = a
                        plan["action_name"] = ACTION_SEARCH
                        trace(trace_id, "SUGGESTED_AREA_ACCEPTED", area=a)
                        break

    previous_action = plan.get("action_name")
    plan = _validate_business_action(plan, updated_state)
    if previous_action == ACTION_SEARCH and plan.get("action_name") == ACTION_NONE:
        trace(trace_id, "SEARCH_BLOCKED", missing=",".join(_missing_search_fields(updated_state)))
        # Prevent hallucinated "Here are the available properties:" when search was blocked
        if plan.get("direct_reply") and re.search(r"(here are|available.*:|let me search)", str(plan.get("direct_reply") or "").lower()):
            plan["direct_reply"] = ""

    closing_intervention = early_closing
    if closing_intervention:
        # Closing replies are handled locally; only contact linking needs CRM.
        # The dedicated CRM handoff below performs a verified contact write.
        # Do not execute CREATE_OR_LINK_LEAD a second time: it can fail before
        # the closing flow persists the number or creates the viewing request.
        plan["action_name"] = ACTION_NONE
        plan["scope"] = SCOPE_BUSINESS
        if closing_intervention.get("phone") and closing_intervention["kind"] == "link_phone":
            updated_state["customer_phone"] = closing_intervention["phone"]
            plan.setdefault("memory_set", {})["customer_phone"] = closing_intervention["phone"]

    action_name = plan[
        "action_name"
    ]
    trace(trace_id, "ACTION_VALIDATED", action=action_name, scope=plan.get("scope", ""))

    runtime_session = dict(
        session
    )

    lead_sync = None

    if (
        plan.get(
            "scope"
        )
        == SCOPE_BUSINESS
    ):
        try:
            lead_sync = (
                website_contact.sync_conversation_lead(
                    tenant=tenant,
                    session=runtime_session,
                    state=updated_state,
                )
            )
        except Exception:
            # Never log contact values; report failures to server operator.
            logging.getLogger(__name__).exception(
                "Website Brain lead sync failed (closing=%s)",
                bool(closing_intervention),
            )
            lead_sync = None

    tool_result = None
    ui_payload = None
    contact_capture = None
    linked_lead_id = (
        str(
            lead_sync[
                "lead_id"
            ]
        )
        if lead_sync
        and lead_sync.get(
            "lead_id"
        )
        else (
            str(
                session[
                    "linked_lead_id"
                ]
            )
            if session.get(
                "linked_lead_id"
            )
            else None
        )
    )

    if linked_lead_id:
        runtime_session[
            "linked_lead_id"
        ] = linked_lead_id

    trace(trace_id, "TOOL_DISPATCH", action=action_name)
    if action_name == ACTION_SEARCH:
        tool_result = (
            website_inventory.search_inventory(
                tenant,
                updated_state,
            )
        )

    elif action_name == ACTION_DETAILS:
        tool_result = (
            _property_details_tool(
                tenant,
                updated_state,
                plan[
                    "action_arguments"
                ],
            )
        )

    elif action_name == ACTION_MEDIA:
        tool_result = (
            _media_tool(
                tenant,
                updated_state,
                plan[
                    "action_arguments"
                ],
            )
        )

        ui_payload = (
            website_media.build_ui_payload(
                tool_result,
                kind="property_media",
            )
        )

    elif action_name == ACTION_LOCATION:
        tool_result = _location_tool(
            tenant,
            updated_state,
            plan[
                "action_arguments"
            ],
        )

        ui_payload = (
            website_location.build_ui_payload(
                tool_result
            )
        )

    elif action_name == ACTION_WEATHER:
        location = str(
            plan[
                "action_arguments"
            ].get(
                "location"
            )
            or updated_state.get(
                "area"
            )
            or ""
        ).strip()

        try:
            tool_result = (
                agent_weather.current_weather(
                    location
                )
            )

        except agent_weather.WeatherToolError as exc:
            tool_result = {
                "tool":
                    agent_weather.TOOL_NAME,

                "version":
                    agent_weather.TOOL_VERSION,

                "ok":
                    False,

                "error":
                    str(exc),

                "location":
                    location,
            }

    elif action_name == ACTION_LEAD:
        contact_result = (
            website_contact.process_contact_identity(
                tenant=tenant,
                session=runtime_session,
                state=updated_state,
            )
        )

        if not contact_result:
            tool_result = {
                "tool":
                    "crm.create_or_link_lead",

                "ok":
                    False,

                "reason":
                    (
                        "The conversation lead exists, but no reliable "
                        "phone/email was captured for identity linking."
                    ),
            }

        else:
            tool_result = {
                "tool":
                    "crm.create_or_link_lead",

                "version":
                    contact_result.get(
                        "version"
                    ),

                "lead_id":
                    contact_result.get(
                        "lead_id"
                    ),

                "lead_created":
                    contact_result.get(
                        "lead_created"
                    ),

                "matched_by":
                    contact_result.get(
                        "matched_by"
                    ),

                "contact_capture_status":
                    contact_result.get(
                        "contact_capture_status"
                    ),
            }

            linked_lead_id = str(
                contact_result[
                    "lead_id"
                ]
            )

            runtime_session[
                "linked_lead_id"
            ] = linked_lead_id

            contact_capture = {
                "status":
                    contact_result[
                        "contact_capture_status"
                    ],

                "lead_id":
                    linked_lead_id,

                "lead_created":
                    contact_result[
                        "lead_created"
                    ],

                "matched_by":
                    contact_result[
                        "matched_by"
                    ],

                "identity":
                    contact_result[
                        "identity"
                    ],

                "version":
                    contact_result[
                        "version"
                    ],
            }


    reply = (
        plan.get("reply", "")
        if action_name in {ACTION_NONE, ACTION_HANDOFF, ACTION_END}
        and not _looks_like_internal_reply(plan.get("reply", ""))
        else ""
    )

    # Record qualification before property sharing when this search completes
    # the customer's required criteria in the same turn.
    if (action_name == ACTION_SEARCH and linked_lead_id
            and isinstance(tool_result, dict)
            and int(tool_result.get("returned_count") or 0) > 0):
        if website_contact.basic_requirements_complete(updated_state):
            stage = website_contact.advance_lead_stage(
                tenant, linked_lead_id, "CONTACTED")
            if lead_sync and stage:
                lead_sync["stage_code"] = stage
            stage = website_contact.advance_lead_stage(
                tenant, linked_lead_id, "QUALIFIED")
            if lead_sync and stage:
                lead_sync["stage_code"] = stage
        stage = website_contact.advance_lead_stage(
            tenant, linked_lead_id, "PROPERTY_SHARED")
        if lead_sync and stage:
            lead_sync["stage_code"] = stage

    updated_state = _update_system_state(
        updated_state,
        plan=plan,
        action_name=action_name,
        tool_result=tool_result,
    )
    # Persist the closing workflow in this tenant's own CRM database.
    contact_saved = False
    request_saved = False
    closing_kind = (closing_intervention or {}).get("kind")
    closing_stage = ((closing_intervention or {}).get("stage")
                     or (current_state.get("_system") or {}).get("closing_stage"))
    closing_reason = ((closing_intervention or {}).get("reason")
                      or (current_state.get("_system") or {}).get("closing_reason"))
    if closing_kind in {"link_phone", "confirmed_contact", "same_whatsapp", "whatsapp_number", "skip_whatsapp", "preferred_time"}:
        try:
            if not linked_lead_id:
                # The contact question must never silently complete without a CRM lead.
                # Attempt to link even if the general business lead sync was skipped.
                recovered = website_contact.sync_conversation_lead(
                    tenant=tenant, session=runtime_session, state=updated_state)
                if recovered and recovered.get("lead_id"):
                    linked_lead_id = str(recovered["lead_id"])
                    runtime_session["linked_lead_id"] = linked_lead_id
            if closing_kind == "link_phone":
                contact_saved = website_handoff.save_contact(
                    tenant, linked_lead_id, phone=closing_intervention["phone"])
                # Create a PENDING viewing handoff immediately after the phone
                # is persisted; preferred time and WhatsApp are optional follow-ups.
                # This never creates a confirmed appointment.
                if contact_saved and closing_reason == "VIEWING":
                    request_saved = bool(website_handoff.save_request(
                        tenant, lead_id=linked_lead_id, kind="VIEWING",
                        property_id=(current_state.get("_system") or {}).get("focused_property_id")))
            elif closing_kind == "confirmed_contact":
                contact_saved = bool(linked_lead_id and updated_state.get("customer_phone"))
                if contact_saved:
                    if closing_reason == "VIEWING":
                        request_saved = bool(website_handoff.save_request(
                            tenant, lead_id=linked_lead_id, kind="VIEWING",
                            property_id=(current_state.get("_system") or {}).get("focused_property_id")))
                    else:
                        request_saved = bool(website_handoff.save_request(
                            tenant, lead_id=linked_lead_id, kind="PROPERTY_FOLLOWUP"))
            elif closing_kind in {"same_whatsapp", "whatsapp_number"}:
                whatsapp = (updated_state.get("customer_phone") if closing_kind == "same_whatsapp"
                            else closing_intervention["phone"])
                contact_saved = website_handoff.save_contact(tenant, linked_lead_id, whatsapp=whatsapp)
            else:
                contact_saved = bool(linked_lead_id)
            if (closing_kind in {"same_whatsapp", "whatsapp_number", "skip_whatsapp"}
                    and contact_saved and closing_reason == "ALTERNATIVE_FOLLOWUP"):
                request_saved = bool(website_handoff.save_request(
                    tenant, lead_id=linked_lead_id, kind="PROPERTY_FOLLOWUP"))
            if closing_kind == "preferred_time" and closing_reason == "VIEWING":
                request_saved = bool(website_handoff.save_request(
                    tenant, lead_id=linked_lead_id, kind="VIEWING",
                    property_id=(current_state.get("_system") or {}).get("focused_property_id"),
                    preferred_time=closing_intervention.get("preferred_time")))
        except Exception:
            # Don't hide the cause of CRM failures from the server operator.
            # Logs never contain customer phone numbers or credentials.
            logging.getLogger(__name__).exception(
                "Website Brain CRM persistence failed (kind=%s, lead_available=%s)",
                closing_kind, bool(linked_lead_id))
            # Preserve any already-committed phone update if the subsequent
            # request insert fails. Never ask the customer to resubmit a saved
            # number just because the viewing table rejected a write.
            request_saved = False
    if closing_kind == "link_phone" and not contact_saved:
        closing_intervention = {"kind": "contact_storage_failed", "stage": "ASK_PHONE"}
    elif (closing_kind == "link_phone" and closing_reason == "VIEWING"
          and not request_saved):
        # Do not claim that a viewing request was filed when the tenant role
        # cannot write brain_agent_requests or no property was selected.
        closing_intervention = {"kind": "viewing_storage_failed", "stage": "ASK_PHONE"}
    if closing_kind in {"same_whatsapp", "whatsapp_number"} and not contact_saved:
        # Never pretend a WhatsApp number was stored when persistence failed.
        closing_intervention = {"kind": "contact_storage_failed", "stage": closing_stage or "ASK_WHATSAPP"}
    if closing_kind in {"same_whatsapp", "whatsapp_number", "skip_whatsapp"} and closing_reason == "ALTERNATIVE_FOLLOWUP" and not request_saved:
        closing_intervention = {"kind": "contact_storage_failed", "stage": closing_stage or "ASK_WHATSAPP"}
    # A positive response to a viewing invitation advances to the existing
    # viewing stage. A pending request still is not a closed deal.
    if (closing_reason == "VIEWING"
            and closing_kind in {"confirm_contact", "ask_phone"}
            and linked_lead_id):
        stage = website_contact.advance_lead_stage(
            tenant, linked_lead_id, "VIEWING")
        if lead_sync and stage:
            lead_sync["stage_code"] = stage
    updated_state, reply = website_closing.after_action(
        updated_state, reply,
        action=action_name,
        tool_result=tool_result if isinstance(tool_result, dict) else None,
        intervention=closing_intervention,
        lead_linked=bool(linked_lead_id),
        contact_saved=contact_saved, request_saved=request_saved,
    )

    plan["post_action_outcome"] = {
        "closing_kind": (closing_intervention or {}).get("kind"),
        "closing_reason": (closing_intervention or {}).get("reason"),
        "closing_stage": (closing_intervention or {}).get("stage"),
        "lead_linked": bool(linked_lead_id),
        "contact_saved": bool(contact_saved),
        "request_saved": bool(request_saved),
    }
    if (
        action_name not in {ACTION_NONE, ACTION_HANDOFF, ACTION_END}
        or not reply
        or closing_intervention
    ):
        reply = _generate_tool_reply(
            tenant=tenant,
            plan=plan,
            state=updated_state,
            customer_message=customer_message,
            tool_result=tool_result,
            history=history,
        )

    trace(trace_id, "RESPONSE_READY", action=action_name, success=bool(reply),
          duration_ms=round((time.perf_counter() - trace_started) * 1000))
    return _json_safe({
        "trace_id": trace_id,
        "phase":
            PHASE,

        "runtime_version":
            RUNTIME_VERSION,

        "performance_mode": (
            "FAST_LOCAL_TEST"
            if _fast_local_enabled_for_plan(
                plan
            )
            else "FULL"
        ),

        "elapsed_ms":
            int(
                (
                    time.perf_counter()
                    - started_at
                )
                * 1000
            ),

        "state":
            updated_state,

        "state_updates":
            plan[
                "memory_set"
            ],

        "clear_fields":
            plan[
                "memory_clear"
            ],

        "scope":
            plan[
                "scope"
            ],

        "intent":
            plan[
                "intent"
            ],

        "response_language":
            plan[
                "response_language"
            ],

        "plan_reason":
            plan[
                "reason"
            ],

        "action_name":
            action_name,

        "location_debug": (
            {
                "property_context_count":
                    len(
                        plan.get(
                            "property_context"
                        )
                        or []
                    ),

                "ui_payload_ready":
                    bool(
                        ui_payload
                        and ui_payload.get(
                            "kind"
                        )
                        == "property_location"
                    ),
            }
            if action_name
            == ACTION_LOCATION
            else None
        ),

        "action_arguments":
            plan[
                "action_arguments"
            ],

        "executed_action":
            (
                action_name
                if action_name
                != ACTION_NONE
                else None
            ),

        "tool_result":
            _json_safe(
                tool_result
            ),

        "ui_payload":
            _json_safe(
                ui_payload
            ),

        "brain_reply":
            reply,

        "provider":
            plan[
                "provider"
            ],

        "model":
            plan[
                "model"
            ],

        "contact_capture":
            contact_capture,

        "lead_sync":
            _json_safe(
                lead_sync
            ),

        "linked_lead_id":
            linked_lead_id,

        "conversation_outcome": (
            "HANDOFF_REQUESTED"
            if action_name
            == ACTION_HANDOFF
            else (
                "ENDED"
                if action_name
                == ACTION_END
                else "CONTINUE"
            )
        ),
    })
