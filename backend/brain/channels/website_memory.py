from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from backend.brain.context import build_tenant_brain_context
from backend.brain.providers.base import AIProviderError


PHASE = "2H-A2"
UNDERSTANDING_VERSION = "website-memory-v7-correction-aware"


REAL_ESTATE_FIELDS = {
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

COMMON_FIELDS = {
    "customer_name",
    "customer_phone",
    "customer_email",
}

ALLOWED_FIELDS = REAL_ESTATE_FIELDS | COMMON_FIELDS


PROPERTY_TYPE_ALIASES = {
    "apartment": "apartment",
    "apartments": "apartment",
    "appartment": "apartment",
    "appartments": "apartment",
    "flat": "apartment",
    "flats": "apartment",

    "villa": "villa",
    "villas": "villa",

    "townhouse": "townhouse",
    "town house": "townhouse",
    "townhouses": "townhouse",

    "office": "office",
    "offices": "office",

    "shop": "shop",
    "shops": "shop",

    "warehouse": "warehouse",
    "warehouses": "warehouse",

    "land": "land",
    "plot": "land",
    "plots": "land",
}


NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


class WebsiteMemoryError(RuntimeError):
    pass


def _safe_json_object(
    text: str,
) -> dict[str, Any]:

    clean = str(text or "").strip()

    if clean.startswith("```"):
        clean = re.sub(
            r"^```(?:json)?",
            "",
            clean,
            flags=re.IGNORECASE,
        ).strip()

        clean = re.sub(
            r"```$",
            "",
            clean,
        ).strip()

    try:
        value = json.loads(clean)

        return (
            value
            if isinstance(value, dict)
            else {}
        )

    except Exception:
        match = re.search(
            r"\{.*\}",
            clean,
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


def _history_payload(
    messages: list[dict[str, Any]],
    limit: int = 10,
) -> list[dict[str, str]]:

    result = []

    for item in messages[-limit:]:

        role = str(
            item.get("role")
            or ""
        ).upper()

        if role not in {
            "CUSTOMER",
            "ASSISTANT",
        }:
            continue

        result.append({
            "role": role,
            "message": str(
                item.get("content")
                or ""
            ),
        })

    return result


def _prompt(
    *,
    tenant: dict[str, Any],
    industry_context: str,
    current_state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> str:

    return f"""
You are the business-memory understanding layer of AgentOS Brain.

You are NOT writing a reply.
You are NOT searching inventory.
You are NOT deciding the next action.

Your only task is to extract NEW or CORRECTED persistent facts
explicitly communicated by the customer in the CURRENT message.

BUSINESS:
{tenant.get('business_name')}

INDUSTRY CONTEXT:
{industry_context}

CURRENT STATE:
{json.dumps(
    current_state,
    ensure_ascii=False,
    default=str,
)}

RECENT CONVERSATION BEFORE THIS MESSAGE:
{json.dumps(
    _history_payload(history),
    ensure_ascii=False,
)}

CURRENT CUSTOMER MESSAGE:
{customer_message}

SUPPORTED FIELDS:

intent:
- "property_search" when customer is looking for a property

purpose:
- SALE for buy / purchase
- RENT for rent / rental

area:
- real-estate location/community/building
- "Marina" in this Dubai real-estate tenant => "Dubai Marina"

property_type:
- apartment
- villa
- townhouse
- office
- shop
- warehouse
- land

bedrooms:
- integer

bathrooms:
- integer

budget_min:
- number

budget_max:
- number

furnishing:
- FURNISHED
- UNFURNISHED
- SEMI_FURNISHED

customer_name
customer_phone
customer_email

RULES:
- Extract every explicit useful business fact in this CURRENT message.
- Do not repeat unchanged state values.
- Preserve previous state by omitting unchanged facts.
- Understand typos such as "appartment".
- 130k = 130000.
- 4.5m = 4500000.
- "4 to 5 million" = budget_min 4000000, budget_max 5000000.
- "around 130k" = budget_max 130000.
- "under 130k" = budget_max 130000.
- "above 100k" = budget_min 100000.
- "two bedroom" = bedrooms 2.
- Social conversation should usually return no state updates.

EXAMPLE:

Message:
"I'm looking for an apartment in Marina."

Return:
{{
  "state_updates": {{
    "intent": "property_search",
    "area": "Dubai Marina",
    "property_type": "apartment"
  }},
  "clear_fields": [],
  "turn_type": "business",
  "confidence": 1.0
}}

EXAMPLE:

Existing state:
{{
  "intent": "property_search",
  "area": "Dubai Marina",
  "property_type": "apartment"
}}

Message:
"Rent. Two bedroom, around 130k."

Return:
{{
  "state_updates": {{
    "purpose": "RENT",
    "bedrooms": 2,
    "budget_max": 130000
  }},
  "clear_fields": [],
  "turn_type": "business",
  "confidence": 1.0
}}

Return ONLY valid JSON:

{{
  "state_updates": {{}},
  "clear_fields": [],
  "turn_type": "business|social|mixed",
  "confidence": 0.0
}}
""".strip()


def _number(
    value: Any,
) -> int | float | None:

    if value in (
        None,
        "",
    ):
        return None

    if isinstance(
        value,
        bool,
    ):
        return None

    if isinstance(
        value,
        (int, float),
    ):
        return value

    raw = (
        str(value)
        .strip()
        .lower()
        .replace(",", "")
    )

    multiplier = Decimal("1")

    if raw.endswith("k"):
        multiplier = Decimal("1000")
        raw = raw[:-1].strip()

    elif raw.endswith("m"):
        multiplier = Decimal("1000000")
        raw = raw[:-1].strip()

    elif raw.endswith("million"):
        multiplier = Decimal("1000000")
        raw = raw[:-7].strip()

    try:
        number = (
            Decimal(raw)
            * multiplier
        )
    except InvalidOperation:
        return None

    if number == number.to_integral_value():
        return int(number)

    return float(number)


def _normalize_area(
    value: Any,
) -> str | None:

    text = re.sub(
        r"\s+",
        " ",
        str(value or "").strip(),
    )

    if not text:
        return None

    aliases = {
        "marina": "Dubai Marina",
        "dubai marina": "Dubai Marina",
    }

    return aliases.get(
        text.lower(),
        text,
    )


def _normalize_updates(
    updates: dict[str, Any],
) -> dict[str, Any]:

    output: dict[str, Any] = {}

    for key, value in updates.items():

        if key not in ALLOWED_FIELDS:
            continue

        if value in (
            None,
            "",
        ):
            continue

        if key == "intent":

            value = str(
                value
            ).strip().lower()

            if value in {
                "property_search",
                "property",
                "search",
                "buy",
                "rent",
            }:
                output["intent"] = "property_search"

        elif key == "purpose":

            value = str(
                value
            ).strip().upper()

            if value in {
                "BUY",
                "PURCHASE",
                "SALE",
            }:
                output["purpose"] = "SALE"
                output.setdefault(
                    "intent",
                    "property_search",
                )

            elif value in {
                "RENT",
                "RENTAL",
            }:
                output["purpose"] = "RENT"
                output.setdefault(
                    "intent",
                    "property_search",
                )

        elif key == "area":

            area = _normalize_area(
                value
            )

            if area:
                output["area"] = area
                output.setdefault(
                    "intent",
                    "property_search",
                )

        elif key == "property_type":

            value = re.sub(
                r"\s+",
                " ",
                str(value)
                .strip()
                .lower(),
            )

            value = PROPERTY_TYPE_ALIASES.get(
                value,
                value,
            )

            if value:
                output[
                    "property_type"
                ] = value

                output.setdefault(
                    "intent",
                    "property_search",
                )

        elif key in {
            "bedrooms",
            "bathrooms",
        }:

            value = _number(
                value
            )

            if value is not None:
                output[key] = int(
                    value
                )

        elif key in {
            "budget_min",
            "budget_max",
        }:

            value = _number(
                value
            )

            if value is not None:
                output[key] = value

        elif key == "furnishing":

            value = (
                str(value)
                .strip()
                .upper()
                .replace(" ", "_")
            )

            aliases = {
                "FURNISHED":
                    "FURNISHED",

                "UNFURNISHED":
                    "UNFURNISHED",

                "SEMI_FURNISHED":
                    "SEMI_FURNISHED",

                "SEMIFURNISHED":
                    "SEMI_FURNISHED",
            }

            if value in aliases:
                output[
                    "furnishing"
                ] = aliases[value]

        else:

            value = str(
                value
            ).strip()

            if value:
                output[key] = value

    return output


def _normalize_clear_fields(
    fields: Any,
) -> list[str]:

    if not isinstance(
        fields,
        list,
    ):
        return []

    return [
        str(field)
        for field in fields
        if str(field) in ALLOWED_FIELDS
    ]


def merge_state(
    current_state: dict[str, Any],
    updates: dict[str, Any],
    clear_fields: list[str],
) -> dict[str, Any]:

    state = dict(
        current_state
        or {}
    )

    for key in clear_fields:
        state.pop(
            key,
            None,
        )

    for key, value in updates.items():
        state[key] = value

    return state


# =============================================================
# Deterministic explicit-fact safety extractor
# =============================================================
#
# IMPORTANT:
# This is NOT the conversational Brain.
# It never writes replies.
# It never chooses actions.
# It never searches the DB.
#
# It is only a low-risk parser for facts explicitly present
# in customer text when the AI memory extractor fails.
#
# AI remains the primary understanding layer.
# =============================================================


def _parse_quantity_word(
    text: str,
) -> int | None:

    value = text.strip().lower()

    if value.isdigit():
        return int(value)

    return NUMBER_WORDS.get(
        value
    )


def _parse_money_token(
    raw: str,
    suffix: str | None = None,
) -> int | float | None:

    token = (
        str(raw or "")
        .strip()
        .lower()
        .replace(",", "")
    )

    suffix = str(
        suffix or ""
    ).strip().lower()

    if suffix in {
        "k",
        "thousand",
    }:
        token += "k"

    elif suffix in {
        "m",
        "million",
    }:
        token += "m"

    return _number(
        token
    )


def _last_assistant_question_field(
    history: list[dict[str, Any]],
) -> str | None:

    for item in reversed(history or []):
        role = str(item.get("role") or "").upper()
        if role != "ASSISTANT":
            continue

        metadata = item.get("metadata") or {}
        if isinstance(metadata, dict):
            field = metadata.get("question_field")
            if field:
                return str(field)

        content = str(item.get("content") or "").strip().lower()

        if "rent or buy" in content:
            return "purpose"
        if "how many bedrooms" in content or "bedrooms would you prefer" in content:
            return "bedrooms"
        if "how many bathrooms" in content or "bathrooms would you prefer" in content:
            return "bathrooms"
        if "budget" in content:
            return "budget_max"
        if "which area" in content or "what area" in content:
            return "area"
        if "what type of property" in content or "property are you looking" in content:
            return "property_type"

    return None


def _extract_short_number_token(
    text: str,
) -> int | None:

    low = str(text or "").strip().lower()

    match = re.search(
        r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b",
        low,
    )

    if not match:
        return None

    return _parse_quantity_word(
        match.group(1)
    )


def _contextual_short_answer_fallback(
    *,
    current_state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> dict[str, Any]:

    text = str(customer_message or "").strip()
    low = text.lower()

    if not text:
        return {}

    last_question_field = _last_assistant_question_field(history)
    if not last_question_field:
        return {}

    updates: dict[str, Any] = {}

    # Purpose carry-over: short direct answer to "rent or buy"
    if last_question_field == "purpose":
        if re.search(r"\b(rent|rental)\b", low):
            updates["purpose"] = "RENT"
            updates["intent"] = "property_search"
        elif re.search(r"\b(buy|purchase|sale)\b", low):
            updates["purpose"] = "SALE"
            updates["intent"] = "property_search"

    elif last_question_field in {"bedrooms", "bathrooms"}:
        value = _extract_short_number_token(text)
        if value is not None:
            updates[last_question_field] = value
            if current_state.get("intent") == "property_search":
                updates.setdefault("intent", "property_search")

    elif last_question_field == "budget_max":
        money = None

        range_match = re.search(
            r"\b(\d+(?:\.\d+)?)\s*(k|m|thousand|million)?\s*(?:to|-)\s*(\d+(?:\.\d+)?)\s*(k|m|thousand|million)?\b",
            low,
        )

        if range_match:
            first_suffix = range_match.group(2) or range_match.group(4)
            first = _parse_money_token(range_match.group(1), first_suffix)
            second = _parse_money_token(range_match.group(3), range_match.group(4))
            if first is not None and second is not None:
                updates["budget_min"] = min(first, second)
                updates["budget_max"] = max(first, second)
        else:
            money_match = re.search(
                r"\b(\d+(?:\.\d+)?)\s*(k|m|thousand|million)?\b",
                low,
            )
            if money_match:
                suffix = money_match.group(2)
                if suffix:
                    money = _parse_money_token(money_match.group(1), suffix)
                else:
                    raw = money_match.group(1)
                    # If customer gives a bare number after a budget question,
                    # prefer using it as written. 150 -> 150, 150000 -> 150000.
                    # A tenant can still refine later with k/m units.
                    money = _number(raw)

            if money is not None:
                if re.search(r"\b(above|over|minimum|min|from)\b", low):
                    updates["budget_min"] = money
                else:
                    updates["budget_max"] = money

    elif last_question_field == "area":
        area = _normalize_area(text)
        if area:
            updates["area"] = area
            updates["intent"] = "property_search"

    elif last_question_field == "property_type":
        normalized = re.sub(r"\s+", " ", low).strip()
        normalized = PROPERTY_TYPE_ALIASES.get(normalized, normalized)
        if normalized in set(PROPERTY_TYPE_ALIASES.values()):
            updates["property_type"] = normalized
            updates["intent"] = "property_search"

    return _normalize_updates(updates)



def _last_assistant_text(
    history: list[dict[str, Any]],
) -> str:
    for item in reversed(
        history or []
    ):
        if str(
            item.get(
                "role"
            )
            or ""
        ).upper() != "ASSISTANT":
            continue

        return str(
            item.get(
                "content"
            )
            or ""
        ).strip().lower()

    return ""


def _explicit_state_controls(
    *,
    current_state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> tuple[
    dict[str, Any],
    list[str],
]:
    """
    Deterministic state-control guardrail.

    This does NOT write replies or decide business actions.
    It only honors explicit customer instructions to:
    - reset prior property requirements;
    - broaden a search;
    - correct a previously stored quantity.

    Explicit customer corrections are stronger than stale context.
    """

    text = str(
        customer_message
        or ""
    ).strip()

    low = re.sub(
        r"\s+",
        " ",
        text.lower(),
    )

    updates: dict[
        str,
        Any,
    ] = {}

    clear_fields: list[str] = []

    # ---------------------------------------------------------
    # Full requirement reset
    # ---------------------------------------------------------
    reset_patterns = [
        r"\bforget\s+(the\s+)?previous\s+(requirements|search|criteria)\b",
        r"\bforget\s+previous\b",
        r"\bclear\s+(the\s+)?previous\s+(requirements|search|criteria)\b",
        r"\bignore\s+(the\s+)?previous\s+(requirements|search|criteria)\b",
        r"\bstart\s+(a\s+)?new\s+search\b",
        r"\bstart\s+over\b",
        r"\breset\s+(the\s+)?search\b",
        r"\bnew\s+property\s+search\b",
    ]

    if any(
        re.search(
            pattern,
            low,
        )
        for pattern in reset_patterns
    ):
        clear_fields.extend(
            sorted(
                REAL_ESTATE_FIELDS
            )
        )

    # ---------------------------------------------------------
    # Explicit broadening:
    # "list all apartments for rent in Dubai Marina"
    # "return all apartments..."
    #
    # Omitted restrictive fields are intentionally cleared.
    # ---------------------------------------------------------
    broaden = (
        re.search(
            r"\b(list|show|return|find)\s+(me\s+)?all\b",
            low,
        )
        or re.search(
            r"\ball\s+(available\s+)?(apartments?|properties|listings)\b",
            low,
        )
        or re.search(
            r"\bany\s+(apartment|property|listing)\b",
            low,
        )
    )

    if broaden:
        clear_fields.extend([
            "bedrooms",
            "bathrooms",
            "budget_min",
            "budget_max",
            "furnishing",
            "community",
            "building",
        ])

    # ---------------------------------------------------------
    # Explicit bedroom correction.
    # Covers:
    # "update bedrooms quantity to 2"
    # "change bedroom count to 2"
    # "adjust bedrooms to 2"
    # ---------------------------------------------------------
    quantity_word = (
        r"\d+|one|two|three|four|five|"
        r"six|seven|eight|nine|ten"
    )

    bedroom_after = re.search(
        rf"\b(?:bedrooms?|bedroom\s+count|bed\s+count)"
        rf"\b[^\dA-Za-z]{{0,20}}"
        rf"(?:to|as|=)?\s*({quantity_word})\b",
        low,
    )

    bedroom_before = re.search(
        rf"\b({quantity_word})\s*"
        rf"(?:bedrooms?|beds?|br)\b",
        low,
    )

    correction_language = re.search(
        r"\b(update|change|adjust|set|make|correct|instead)\b",
        low,
    )

    if bedroom_after:
        value = _parse_quantity_word(
            bedroom_after.group(
                1
            )
        )

        if value is not None:
            updates[
                "bedrooms"
            ] = value

            updates.setdefault(
                "intent",
                "property_search",
            )

    elif (
        bedroom_before
        and correction_language
    ):
        value = _parse_quantity_word(
            bedroom_before.group(
                1
            )
        )

        if value is not None:
            updates[
                "bedrooms"
            ] = value

            updates.setdefault(
                "intent",
                "property_search",
            )

    # ---------------------------------------------------------
    # Contextual correction:
    # Assistant: "Would you like to adjust your bedroom count to 2?"
    # Customer:  "yes adjust count to 2"
    # ---------------------------------------------------------
    last_assistant = _last_assistant_text(
        history
    )

    generic_count = re.search(
        rf"\b(?:adjust|change|update|set|make)"
        rf"\s+(?:the\s+)?(?:count|quantity)"
        rf"\s+(?:to|as)?\s*({quantity_word})\b",
        low,
    )

    if (
        generic_count
        and (
            "bedroom" in last_assistant
            or "bedrooms" in current_state
        )
    ):
        value = _parse_quantity_word(
            generic_count.group(
                1
            )
        )

        if value is not None:
            updates[
                "bedrooms"
            ] = value

            updates.setdefault(
                "intent",
                "property_search",
            )

    # "yes adjust count to 2" can omit the noun entirely.
    yes_count = re.search(
        rf"\b(?:yes|yeah|yep|sure|okay|ok)"
        rf".*?\b(?:adjust|change|update|set|make)"
        rf".*?\b({quantity_word})\b",
        low,
    )

    if (
        yes_count
        and "bedroom" in last_assistant
    ):
        value = _parse_quantity_word(
            yes_count.group(
                1
            )
        )

        if value is not None:
            updates[
                "bedrooms"
            ] = value

            updates.setdefault(
                "intent",
                "property_search",
            )

    # ---------------------------------------------------------
    # Explicit "no bedroom restriction" language.
    # ---------------------------------------------------------
    if re.search(
        r"\b(any|all)\s+bedrooms?\b|"
        r"\bno\s+bedroom\s+(preference|restriction)\b",
        low,
    ):
        clear_fields.append(
            "bedrooms"
        )

    # Dedupe while preserving order.
    clear_fields = list(
        dict.fromkeys(
            clear_fields
        )
    )

    return (
        _normalize_updates(
            updates
        ),
        _normalize_clear_fields(
            clear_fields
        ),
    )


def _explicit_fact_fallback(
    customer_message: str,
) -> dict[str, Any]:

    text = str(
        customer_message
        or ""
    ).strip()

    low = text.lower()

    updates: dict[
        str,
        Any,
    ] = {}

    # ---------------------------------------------------------
    # Purpose
    # ---------------------------------------------------------

    if re.search(
        r"\b(rent|rental|renting)\b",
        low,
    ):
        updates[
            "purpose"
        ] = "RENT"

        updates[
            "intent"
        ] = "property_search"

    elif re.search(
        r"\b(buy|buying|purchase|purchasing)\b",
        low,
    ):
        updates[
            "purpose"
        ] = "SALE"

        updates[
            "intent"
        ] = "property_search"

    # ---------------------------------------------------------
    # Property type
    # ---------------------------------------------------------

    for alias, canonical in sorted(
        PROPERTY_TYPE_ALIASES.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    ):

        if re.search(
            rf"\b{re.escape(alias)}\b",
            low,
        ):

            updates[
                "property_type"
            ] = canonical

            updates.setdefault(
                "intent",
                "property_search",
            )

            break

    # ---------------------------------------------------------
    # Property-search intent when explicit property seeking
    # language is present.
    # ---------------------------------------------------------

    if (
        updates.get(
            "property_type"
        )
        and re.search(
            r"\b("
            r"looking\s+for|"
            r"searching\s+for|"
            r"need|"
            r"want|"
            r"find|"
            r"interested\s+in"
            r")\b",
            low,
        )
    ):
        updates[
            "intent"
        ] = "property_search"

    # ---------------------------------------------------------
    # Area aliases
    # ---------------------------------------------------------

    if re.search(
        r"\b(?:dubai|duabi)\s+marina\b|\bmarina\b",
        low,
    ):
        updates[
            "area"
        ] = "Dubai Marina"

        updates.setdefault(
            "intent",
            "property_search",
        )

    elif re.search(
        r"\bjbr\b|\bjumeirah\s+beach\s+residence\b",
        low,
    ):
        updates[
            "area"
        ] = "JBR"

        updates.setdefault(
            "intent",
            "property_search",
        )

    elif re.search(
        r"\bdowntown\s+dubai\b|\bdubai\s+downtown\b",
        low,
    ):
        updates[
            "area"
        ] = "Downtown Dubai"

        updates.setdefault(
            "intent",
            "property_search",
        )

    # ---------------------------------------------------------
    # Bedrooms / bathrooms
    # ---------------------------------------------------------

    bedroom_match = re.search(
        r"\b("
        r"\d+|"
        r"one|two|three|four|five|"
        r"six|seven|eight|nine|ten"
        r")\s*"
        r"(?:bed(?:room)?s?|br)\b",
        low,
    )

    if bedroom_match:

        value = _parse_quantity_word(
            bedroom_match.group(
                1
            )
        )

        if value is not None:

            updates[
                "bedrooms"
            ] = value

    bathroom_match = re.search(
        r"\b("
        r"\d+|"
        r"one|two|three|four|five|"
        r"six|seven|eight|nine|ten"
        r")\s*"
        r"(?:bath(?:room)?s?)\b",
        low,
    )

    if bathroom_match:

        value = _parse_quantity_word(
            bathroom_match.group(
                1
            )
        )

        if value is not None:

            updates[
                "bathrooms"
            ] = value

    # ---------------------------------------------------------
    # Budget range:
    # "4 to 5 million"
    # "4-5m"
    # ---------------------------------------------------------

    range_match = re.search(
        r"\b(\d+(?:\.\d+)?)\s*"
        r"(k|m|thousand|million)?"
        r"\s*(?:to|-)\s*"
        r"(\d+(?:\.\d+)?)\s*"
        r"(k|m|thousand|million)\b",
        low,
    )

    if range_match:

        first_suffix = (
            range_match.group(2)
            or range_match.group(4)
        )

        first = _parse_money_token(
            range_match.group(1),
            first_suffix,
        )

        second = _parse_money_token(
            range_match.group(3),
            range_match.group(4),
        )

        if (
            first is not None
            and second is not None
        ):

            updates[
                "budget_min"
            ] = min(
                first,
                second,
            )

            updates[
                "budget_max"
            ] = max(
                first,
                second,
            )

    else:

        money_match = re.search(
            r"\b("
            r"\d+(?:\.\d+)?"
            r")\s*"
            r"(k|m|thousand|million)\b",
            low,
        )

        if money_match:

            amount = _parse_money_token(
                money_match.group(1),
                money_match.group(2),
            )

            if amount is not None:

                if re.search(
                    r"\b("
                    r"above|over|minimum|min|from"
                    r")\b",
                    low,
                ):

                    updates[
                        "budget_min"
                    ] = amount

                else:
                    # "around", "under", "up to", or bare budget
                    # are treated as maximum for qualification.
                    updates[
                        "budget_max"
                    ] = amount

    # ---------------------------------------------------------
    # Furnishing
    # ---------------------------------------------------------

    if re.search(
        r"\bsemi[\s-]?furnished\b",
        low,
    ):
        updates[
            "furnishing"
        ] = "SEMI_FURNISHED"

    elif re.search(
        r"\bunfurnished\b",
        low,
    ):
        updates[
            "furnishing"
        ] = "UNFURNISHED"

    elif re.search(
        r"\bfurnished\b",
        low,
    ):
        updates[
            "furnishing"
        ] = "FURNISHED"

    # ---------------------------------------------------------
    # Customer name
    # ---------------------------------------------------------

    name_match = re.search(
        r"\b(?:my\s+name\s+is|i\s+am|i'm)\s+"
        r"([A-Za-z][A-Za-z .'-]{1,60})\b",
        text,
        flags=re.IGNORECASE,
    )

    if name_match:
        candidate = re.sub(
            r"\s+",
            " ",
            name_match.group(
                1
            ).strip(),
        )

        # Avoid treating common business phrases as a name.
        if not re.search(
            r"\b(looking|searching|interested|want|need|rent|buy)\b",
            candidate,
            flags=re.IGNORECASE,
        ):
            updates[
                "customer_name"
            ] = candidate.title()

    # ---------------------------------------------------------
    # Email
    # ---------------------------------------------------------

    email_match = re.search(
        r"\b[A-Z0-9._%+-]+"
        r"@[A-Z0-9.-]+"
        r"\.[A-Z]{2,}\b",
        text,
        flags=re.IGNORECASE,
    )

    if email_match:
        updates[
            "customer_email"
        ] = email_match.group(
            0
        ).lower()

    # ---------------------------------------------------------
    # Phone
    # Conservative: requires at least 7 digits.
    # ---------------------------------------------------------

    phone_match = re.search(
        r"(?<!\w)"
        r"(\+?\d[\d\s\-()]{6,}\d)"
        r"(?!\w)",
        text,
    )

    if phone_match:

        phone = re.sub(
            r"[^\d+]",
            "",
            phone_match.group(
                1
            ),
        )

        digit_count = len(
            re.sub(
                r"\D",
                "",
                phone,
            )
        )

        if digit_count >= 7:
            updates[
                "customer_phone"
            ] = phone

    return _normalize_updates(
        updates
    )


def _run_ai_extraction(
    context,
    *,
    tenant: dict[str, Any],
    current_state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> dict[str, Any]:

    try:

        raw = context.provider.generate(
            _prompt(
                tenant=tenant,
                industry_context=(
                    context
                    .industry_module
                    .prompt_context(
                        tenant
                    )
                ),
                current_state=
                    current_state,
                history=
                    history,
                customer_message=
                    customer_message,
            ),
            structured=True,
            max_tokens=320,
            temperature=0.0,
        )

    except AIProviderError as exc:

        raise WebsiteMemoryError(
            f"AI understanding failed: {exc.code}"
        ) from exc

    result = _safe_json_object(
        raw
    )

    if not result:
        raise WebsiteMemoryError(
            "AI understanding returned invalid structured output."
        )

    return result


def understand_and_update(
    *,
    tenant: dict[str, Any],
    current_state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> dict[str, Any]:
    """
    Phase 2H-A2 hybrid memory understanding.

    AI is the primary semantic understanding layer.

    Deterministic explicit-fact parsing is only a fallback /
    guardrail for low-risk facts explicitly written by the
    customer. It never writes replies and never decides actions.
    """

    anonymous_user = {
        "id": None,
        "full_name":
            "Website Visitor",
        "role":
            "PUBLIC",
        "permissions":
            [],
    }

    context = (
        build_tenant_brain_context(
            tenant,
            anonymous_user,
        )
    )

    ai_error = None

    try:
        ai_result = _run_ai_extraction(
            context,
            tenant=tenant,
            current_state=
                current_state,
            history=
                history,
            customer_message=
                customer_message,
        )

    except WebsiteMemoryError as exc:
        # Provider failure must not destroy an otherwise explicit
        # Website conversation turn.
        #
        # The deterministic explicit/contextual extractors below can
        # still safely capture facts such as:
        #   apartment / Marina / RENT / 2 bedrooms / 130k
        #
        # AI-generated language and business actions still remain
        # governed by their own safe fallback layers.
        ai_error = str(
            exc
        )

        ai_result = {
            "state_updates": {},
            "clear_fields": [],
            "turn_type": "mixed",
            "confidence": 0.0,
        }

    raw_ai_updates = (
        ai_result.get(
            "state_updates"
        )
    )

    if not isinstance(
        raw_ai_updates,
        dict,
    ):
        raw_ai_updates = {}

    ai_updates = (
        _normalize_updates(
            raw_ai_updates
        )
    )

    clear_fields = (
        _normalize_clear_fields(
            ai_result.get(
                "clear_fields"
            )
        )
    )

    raw_turn_type = str(
        ai_result.get(
            "turn_type"
        )
        or ""
    ).strip().lower()

    turn_type = (
        raw_turn_type
        if raw_turn_type
        in {
            "business",
            "social",
            "mixed",
        }
        else "mixed"
    )

    confidence = (
        ai_result.get(
            "confidence"
        )
    )

    # ---------------------------------------------------------
    # Explicit fact guardrail.
    #
    # AI stays primary.
    #
    # The fallback parser only fills fields the AI missed.
    # It NEVER overwrites a valid AI extraction.
    # ---------------------------------------------------------

    explicit_updates = (
        _explicit_fact_fallback(
            customer_message
        )
    )

    (
        control_updates,
        control_clear_fields,
    ) = _explicit_state_controls(
        current_state=current_state,
        history=history,
        customer_message=customer_message,
    )

    contextual_updates = (
        _contextual_short_answer_fallback(
            current_state=current_state,
            history=history,
            customer_message=customer_message,
        )
    )

    clear_fields = _normalize_clear_fields(
        list(clear_fields)
        + list(
            control_clear_fields
        )
    )

    fallback_updates = dict(
        explicit_updates
    )

    # Context-aware carry-over is stronger than the plain explicit parser
    # for short replies like: "3" after "How many bedrooms?"
    fallback_updates.update(
        contextual_updates
    )

    # If AI was unavailable but deterministic extraction found business
    # requirements, classify this turn as business so the normal
    # qualification/search flow can continue.
    if (
        ai_error
        and any(
            key in REAL_ESTATE_FIELDS
            for key in fallback_updates
        )
    ):
        turn_type = "business"

    final_updates = dict(
        fallback_updates
    )

    # AI is primary for normal understanding.
    final_updates.update(
        ai_updates
    )

    # Explicit customer state-control instructions are stronger than
    # inferred/stale context.
    for field in control_clear_fields:
        if field not in control_updates:
            final_updates.pop(
                field,
                None,
            )

    final_updates.update(
        control_updates
    )

    if (
        control_updates
        or control_clear_fields
    ):
        turn_type = "business"

    guardrail_used = any(
        key not in ai_updates
        for key in fallback_updates
    )

    new_state = merge_state(
        current_state,
        final_updates,
        clear_fields,
    )

    return {
        "state":
            new_state,

        "state_updates":
            final_updates,

        "clear_fields":
            clear_fields,

        "turn_type":
            turn_type,

        "confidence":
            confidence,

        "provider":
            context
            .provider
            .provider_name,

        "model":
            context
            .provider
            .model_name,

        "understanding_version":
            UNDERSTANDING_VERSION,

        "guardrail_used":
            guardrail_used,

        "ai_state_updates":
            ai_updates,

        "guardrail_state_updates":
            fallback_updates,

        "contextual_state_updates":
            contextual_updates,

        "control_state_updates":
            control_updates,

        "control_clear_fields":
            control_clear_fields,

        "ai_available":
            ai_error is None,

        "ai_error":
            ai_error,
    }
