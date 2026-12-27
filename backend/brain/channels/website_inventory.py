from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID
from typing import Any

from backend.brain.context import build_tenant_brain_context
from backend.brain.providers.base import AIProviderError
from backend.tenant.service import tenant_conn


PHASE = "2H-A4"
TOOL_NAME = "inventory.search"
TOOL_VERSION = "tenant-inventory-v3-mature-conversation"
REPLY_VERSION = "grounded-inventory-reply-v3-mature"

MAX_RESULTS = 5


def _json_safe(
    value: Any,
) -> Any:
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
            str(k):
                _json_safe(v)
            for k, v
            in value.items()
        }

    if isinstance(
        value,
        (list, tuple, set),
    ):
        return [
            _json_safe(v)
            for v in value
        ]

    return value



def _clean_text(value: Any) -> str:
    text = str(value or "").strip()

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

    return " ".join(
        line.strip()
        for line in text.splitlines()
        if line.strip()
    )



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

    markers = [
        "we are given",
        "we must",
        "actual tool result",
        "remembered customer requirements",
        "latest customer message",
        "strict grounding rules",
        "steps:",
        "natural response idea",
        "the problem states",
        "return only",
        "we have one active listing",
    ]

    if any(
        marker in low
        for marker in markers
    ):
        return True

    if len(
        text
    ) > 900:
        return True

    return False


def _extract_reply_json(
    raw: str,
) -> str:
    payload = _safe_json_object(
        raw
    )

    reply = _clean_text(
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

def _filters_from_state(
    state: dict[str, Any],
) -> dict[str, Any]:
    """
    Build only deterministic inventory filters.

    The LLM does not create SQL filters.
    """
    filters: dict[str, Any] = {
        "status": "ACTIVE",
    }

    purpose = str(
        state.get("purpose")
        or ""
    ).strip().upper()

    if purpose in {
        "SALE",
        "RENT",
    }:
        filters["purpose"] = purpose

    area = str(
        state.get("area")
        or ""
    ).strip()

    if area:
        filters["area"] = area

    property_type = str(
        state.get("property_type")
        or ""
    ).strip()

    if property_type:
        filters[
            "property_type"
        ] = property_type

    for field in (
        "bedrooms",
        "bathrooms",
        "budget_min",
        "budget_max",
    ):
        value = state.get(field)

        if value not in (
            None,
            "",
        ):
            filters[field] = value

    furnishing = str(
        state.get("furnishing")
        or ""
    ).strip()

    if furnishing:
        filters[
            "furnishing"
        ] = furnishing

    return filters



def _attach_media(
    tenant: dict[str, Any],
    properties: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    property_ids = [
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

    if not property_ids:
        return properties

    with tenant_conn(
        tenant
    ) as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                property_id,
                media_type,
                file_url,
                caption,
                display_order
            FROM property_media
            WHERE property_id = ANY(%s::uuid[])
            ORDER BY
                property_id,
                display_order,
                created_at,
                id
            """,
            (
                property_ids,
            ),
        ).fetchall()

    grouped: dict[
        str,
        list[
            dict[str, Any]
        ]
    ] = {}

    for row in rows:
        property_id = str(
            row[
                "property_id"
            ]
        )

        bucket = grouped.setdefault(
            property_id,
            [],
        )

        if len(
            bucket
        ) >= 12:
            continue

        bucket.append({
            "id":
                str(
                    row[
                        "id"
                    ]
                ),

            "media_type":
                row[
                    "media_type"
                ],

            "url":
                row[
                    "file_url"
                ],

            "caption":
                row[
                    "caption"
                ],

            "display_order":
                row[
                    "display_order"
                ],
        })

    enriched = []

    for item in properties:
        result = dict(
            item
        )

        media = grouped.get(
            str(
                item.get(
                    "id"
                )
            ),
            [],
        )

        result[
            "media"
        ] = media

        result[
            "media_count"
        ] = len(
            media
        )

        result[
            "primary_image_url"
        ] = next(
            (
                media_item[
                    "url"
                ]
                for media_item
                in media
                if media_item[
                    "media_type"
                ] == "IMAGE"
            ),
            None,
        )

        enriched.append(
            result
        )

    return enriched


def build_property_results_ui(
    tool_result: dict[str, Any],
) -> dict[str, Any]:
    cards = []

    for item in (
        tool_result.get(
            "properties"
        )
        or []
    ):
        cards.append({
            "property_id":
                str(
                    item.get(
                        "id"
                    )
                    or ""
                ),

            "reference_number":
                item.get(
                    "reference_number"
                ),

            "title":
                item.get(
                    "title"
                ),

            "price":
                item.get(
                    "price"
                ),

            "currency":
                item.get(
                    "currency"
                )
                or "AED",

            "area":
                item.get(
                    "area"
                ),

            "community":
                item.get(
                    "community"
                ),

            "building":
                item.get(
                    "building"
                ),

            "bedrooms":
                item.get(
                    "bedrooms"
                ),

            "bathrooms":
                item.get(
                    "bathrooms"
                ),

            "purpose":
                item.get(
                    "purpose"
                ),

            "property_type":
                item.get(
                    "property_type"
                ),

            "primary_image_url":
                item.get(
                    "primary_image_url"
                ),

            "media":
                item.get(
                    "media"
                )
                or [],

            "media_count":
                item.get(
                    "media_count"
                )
                or 0,
        })

    return {
        "kind":
            "property_results",

        "cards":
            cards,

        "count":
            len(
                cards
            ),
    }


def search_inventory(
    tenant: dict[str, Any],
    state: dict[str, Any],
    *,
    limit: int = MAX_RESULTS,
) -> dict[str, Any]:
    """
    Deterministic tenant-scoped Real Estate search.

    The tenant object is resolved before this function is called.
    No tenant ID is accepted from the model/customer.
    """
    safe_limit = max(
        1,
        min(
            int(limit),
            MAX_RESULTS,
        ),
    )

    filters = _filters_from_state(
        state
    )

    clauses = [
        "status = 'ACTIVE'"
    ]

    params: list[Any] = []

    if filters.get("purpose"):
        clauses.append(
            "purpose = %s"
        )
        params.append(
            filters["purpose"]
        )

    if filters.get("area"):
        clauses.append(
            "("
            "area ILIKE %s "
            "OR community ILIKE %s "
            "OR building ILIKE %s"
            ")"
        )

        like = (
            f"%{filters['area']}%"
        )

        params.extend(
            [
                like,
                like,
                like,
            ]
        )

    if filters.get(
        "property_type"
    ):
        clauses.append(
            "LOWER(property_type) = LOWER(%s)"
        )

        params.append(
            filters[
                "property_type"
            ]
        )

    if filters.get(
        "bedrooms"
    ) is not None:
        clauses.append(
            "bedrooms = %s"
        )
        params.append(
            int(
                filters[
                    "bedrooms"
                ]
            )
        )

    if filters.get(
        "bathrooms"
    ) is not None:
        clauses.append(
            "bathrooms >= %s"
        )
        params.append(
            filters[
                "bathrooms"
            ]
        )

    if filters.get(
        "budget_min"
    ) is not None:
        clauses.append(
            "price >= %s"
        )
        params.append(
            filters[
                "budget_min"
            ]
        )

    if filters.get(
        "budget_max"
    ) is not None:
        clauses.append(
            "price <= %s"
        )
        params.append(
            filters[
                "budget_max"
            ]
        )

    if filters.get(
        "furnishing"
    ):
        clauses.append(
            "LOWER(COALESCE(furnishing,'')) = LOWER(%s)"
        )
        params.append(
            filters[
                "furnishing"
            ]
        )

    where_sql = (
        " AND ".join(
            clauses
        )
    )

    order_sql = (
        "price DESC NULLS LAST, updated_at DESC"
    )

    if filters.get(
        "budget_max"
    ) is not None:
        order_sql = (
            "ABS(COALESCE(price,0) - %s) ASC, "
            "updated_at DESC"
        )

        order_params = [
            filters[
                "budget_max"
            ]
        ]
    else:
        order_params = []

    count_query = f"""
        SELECT COUNT(*)::int AS total
        FROM properties
        WHERE {where_sql}
    """

    result_query = f"""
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
            longitude,
            updated_at
        FROM properties
        WHERE {where_sql}
        ORDER BY {order_sql}
        LIMIT %s
    """

    with tenant_conn(
        tenant
    ) as conn:
        count_row = conn.execute(
            count_query,
            tuple(params),
        ).fetchone()

        rows = conn.execute(
            result_query,
            tuple(
                params
                + order_params
                + [safe_limit]
            ),
        ).fetchall()

    properties = [
        _json_safe(
            dict(row)
        )
        for row in rows
    ]

    properties = _attach_media(
        tenant,
        properties,
    )

    # Only broaden location after an unsuccessful exact search. Keep the
    # requested area in state and in the original search filters.
    alternative_areas = []
    if not properties and filters.get("area") and filters.get("budget_max") is not None:
        alt_clauses = ["status = 'ACTIVE'", "area IS NOT NULL", "TRIM(area) <> ''"]
        alt_params = []
        # Keep every qualification except the requested area. This ensures
        # suggested areas actually match the customer's bedroom, type,
        # furnishing and price requirements.
        if filters.get("purpose"):
            alt_clauses.append("purpose = %s")
            alt_params.append(filters["purpose"])
        if filters.get("property_type"):
            alt_clauses.append("LOWER(property_type) = LOWER(%s)")
            alt_params.append(filters["property_type"])
        if filters.get("bedrooms") is not None:
            alt_clauses.append("bedrooms = %s")
            alt_params.append(int(filters["bedrooms"]))
        if filters.get("bathrooms") is not None:
            alt_clauses.append("bathrooms >= %s")
            alt_params.append(int(filters["bathrooms"]))
        if filters.get("budget_min") is not None:
            alt_clauses.append("price >= %s")
            alt_params.append(filters["budget_min"])
        if filters.get("budget_max") is not None:
            alt_clauses.append("price <= %s")
            alt_params.append(filters["budget_max"])
        if filters.get("furnishing"):
            alt_clauses.append("LOWER(COALESCE(furnishing,'')) = LOWER(%s)")
            alt_params.append(filters["furnishing"])
        alt_clauses.append("LOWER(TRIM(area)) <> LOWER(TRIM(%s))")
        alt_params.append(filters["area"])
        # The query is grouped by actual inventory area; no area names are invented.
        with tenant_conn(tenant) as conn:
            alt_rows = conn.execute(
                "SELECT area, COUNT(*)::int AS listing_count, "
                "MIN(price) AS starting_price, currency "
                "FROM properties WHERE " + " AND ".join(alt_clauses) +
                " GROUP BY area, currency ORDER BY listing_count DESC, area ASC LIMIT 8",
                tuple(alt_params),
            ).fetchall()
        alternative_areas = [_json_safe(dict(row)) for row in alt_rows]

    return {
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "source":
            "tenant_properties",

        "tenant_id":
            str(
                tenant["id"]
            ),

        "filters":
            _json_safe(
                filters
            ),

        "total_count":
            int(
                count_row[
                    "total"
                ]
                or 0
            ),

        "returned_count":
            len(
                properties
            ),

        "properties":
            properties,
        "alternative_areas": alternative_areas,
        "location_fallback": bool(alternative_areas),
    }


def _location_text(
    property_row: dict[str, Any],
) -> str:
    values = []

    for field in (
        "building",
        "community",
        "area",
    ):
        value = str(
            property_row.get(
                field
            )
            or ""
        ).strip()

        if (
            value
            and value.lower()
            not in {
                item.lower()
                for item in values
            }
        ):
            values.append(
                value
            )

    return ", ".join(
        values[:3]
    )


def _money_text(
    value: Any,
    currency: str,
) -> str:
    if value in (
        None,
        "",
    ):
        return ""

    try:
        number = float(
            value
        )

        if number.is_integer():
            rendered = (
                f"{int(number):,}"
            )
        else:
            rendered = (
                f"{number:,.2f}"
            )

    except Exception:
        rendered = str(
            value
        )

    return (
        f"{rendered} "
        f"{currency or 'AED'}"
    ).strip()


def deterministic_reply(
    tool_result: dict[str, Any],
) -> str:
    properties = (
        tool_result.get(
            "properties"
        )
        or []
    )

    alternatives = tool_result.get("alternative_areas") or []
    if not properties and alternatives:
        filters = tool_result.get("filters") or {}
        requested = str(filters.get("area") or "that area")
        names = ", ".join(str(item["area"]) for item in alternatives[:5])
        criteria = []
        bedrooms = filters.get("bedrooms")
        if bedrooms is not None:
            criteria.append(f"{bedrooms}-bedroom")
        purpose = str(filters.get("purpose") or "").upper()
        if purpose == "RENT":
            criteria.append("rental")
        elif purpose == "SALE":
            criteria.append("property for sale")
        property_type = str(filters.get("property_type") or "").strip()
        if property_type:
            criteria.append(property_type.lower())
        budget_max = filters.get("budget_max")
        if budget_max is not None:
            criteria.append(f"up to {_money_text(budget_max, 'AED')}")
        summary = " ".join(criteria)
        lead = f"I couldn't find {summary} in {requested}." if summary else f"I couldn't find a match in {requested}."
        return f"{lead} I can check matching options in {names}. Would you like to see them?"

    if not properties:
        return (
            "I couldn't find an active listing that matches those "
            "requirements right now. If you'd like, we can broaden "
            "one of the requirements and check again."
        )

    if len(properties) == 1:
        item = properties[0]

        pieces = [
            str(
                item.get(
                    "title"
                )
                or "a matching property"
            ).strip()
        ]

        if item.get(
            "bedrooms"
        ) is not None:
            pieces.append(
                f"{item['bedrooms']}-bedroom"
            )

        location = _location_text(
            item
        )

        if location:
            pieces.append(
                f"in {location}"
            )

        price = _money_text(
            item.get(
                "price"
            ),
            str(
                item.get(
                    "currency"
                )
                or "AED"
            ),
        )

        if price:
            pieces.append(
                f"at {price}"
            )

        ref = str(
            item.get(
                "reference_number"
            )
            or ""
        ).strip()

        suffix = (
            f" Reference: {ref}."
            if ref
            else ""
        )

        return (
            "I found a matching option: "
            + ", ".join(
                pieces
            )
            + "."
            + suffix
            + " Would you like me to tell you more about it?"
        )

    summaries = []

    for item in properties[:3]:
        bits = [
            str(
                item.get(
                    "title"
                )
                or "Property"
            ).strip()
        ]

        price = _money_text(
            item.get(
                "price"
            ),
            str(
                item.get(
                    "currency"
                )
                or "AED"
            ),
        )

        if price:
            bits.append(
                price
            )

        ref = str(
            item.get(
                "reference_number"
            )
            or ""
        ).strip()

        if ref:
            bits.append(
                f"ref {ref}"
            )

        summaries.append(
            " — ".join(
                bits
            )
        )

    return (
        f"I found {tool_result.get('total_count', len(properties))} "
        "matching active listings. "
        + "; ".join(
            summaries
        )
        + ". Which one would you like to know more about?"
    )


def _reply_prompt(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    tool_result: dict[str, Any],
) -> str:
    # Do not expose tenant ids or internal tool metadata to model.
    public_result = {
        "total_count":
            tool_result.get(
                "total_count"
            ),

        "filters":
            tool_result.get(
                "filters"
            ),

        "properties":
            tool_result.get(
                "properties"
            ),
    }

    return f"""
You are the customer-facing AgentOS assistant for:
{tenant.get('business_name')}

Channel:
Inbound Website Chat

The deterministic AgentOS inventory tool has already searched
THIS tenant's database.

Remembered customer requirements:
{json.dumps(
    state,
    ensure_ascii=False,
    default=str,
)}

Latest customer message:
{customer_message}

ACTUAL TOOL RESULT:
{json.dumps(
    public_result,
    ensure_ascii=False,
    default=str,
)}

Write a concise, natural customer-facing response.

STRICT GROUNDING RULES:
- Use ONLY listings present in ACTUAL TOOL RESULT.
- Never invent a listing.
- Never invent a reference number, title, building, area, bedroom
  count, bathroom count, furnishing, size or price.
- Never say a property is available unless it appears in the result.
- Never claim a booking/viewing has been made.
- Never claim you contacted an agent.
- If total_count is 0, clearly say no matching active listing was
  found and offer to broaden/refine requirements.
- If listings exist, mention at most 3.
- Include reference numbers when available.
- This is the FIRST value-delivery step after qualification.
- Do NOT show, offer, describe or embed images/media unless the customer explicitly asks for media in a later turn.
- Do NOT ask for phone, email or name in this first inventory response.
- End with ONE natural next question, preferably asking which option they want to know more about.
- Do not interrogate the customer with several questions.
- Do not expose internal JSON, tools, database names or tenant IDs.
- No markdown table.
- No reasoning.
- No <think> tags.
- Keep the reply useful but short.

Return ONLY valid JSON in this exact shape:

{{
  "reply": "grounded customer-facing reply"
}}
""".strip()


def grounded_reply(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    tool_result: dict[str, Any],
) -> dict[str, Any]:
    """
    Let the provider phrase the deterministic result.

    If the provider fails, the deterministic fallback still returns
    only information from the DB result.
    """
    fallback = deterministic_reply(
        tool_result
    )
    if tool_result.get("location_fallback"):
        return {"reply": fallback, "reply_source": "verified_area_fallback",
                "provider": None, "model": None, "reply_version": REPLY_VERSION}

    anonymous_user = {
        "id": None,
        "full_name":
            "Website Visitor",
        "role":
            "PUBLIC",
        "permissions":
            [],
    }

    try:
        context = build_tenant_brain_context(
            tenant,
            anonymous_user,
        )

        raw = context.provider.generate(
            _reply_prompt(
                tenant=tenant,
                state=state,
                customer_message=
                    customer_message,
                tool_result=
                    tool_result,
            ),
            structured=True,
            max_tokens=220,
            temperature=0.2,
        )

        reply = _extract_reply_json(
            raw
        )

        if not reply:
            return {
                "reply": fallback,
                "reply_source":
                    "deterministic_fallback",

                "provider":
                    context
                    .provider
                    .provider_name,

                "model":
                    context
                    .provider
                    .model_name,

                "reply_version":
                    REPLY_VERSION,
            }

        return {
            "reply": reply,
            "reply_source":
                "ai_grounded_structured",

            "provider":
                context
                .provider
                .provider_name,

            "model":
                context
                .provider
                .model_name,

            "reply_version":
                REPLY_VERSION,
        }

    except (
        AIProviderError,
        ValueError,
    ):
        return {
            "reply": fallback,
            "reply_source":
                "deterministic_fallback",

            "provider":
                None,

            "model":
                None,

            "reply_version":
                REPLY_VERSION,
        }


def search_and_reply(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
) -> dict[str, Any]:
    tool_result = search_inventory(
        tenant,
        state,
    )

    reply_result = grounded_reply(
        tenant=tenant,
        state=state,
        customer_message=
            customer_message,
        tool_result=
            tool_result,
    )

    return {
        "executed_action":
            "SEARCH_INVENTORY",

        "tool_result":
            tool_result,

        # A9 client behavior:
        # inventory search provides conversational value first.
        # Media/UI cards are delivered only after an explicit media request.
        "ui_payload":
            None,

        "reply":
            reply_result[
                "reply"
            ],

        "reply_source":
            reply_result[
                "reply_source"
            ],

        "provider":
            reply_result[
                "provider"
            ],

        "model":
            reply_result[
                "model"
            ],

        "reply_version":
            reply_result[
                "reply_version"
            ],
    }
