from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from backend.brain.context import build_tenant_brain_context
from backend.brain.providers.base import AIProviderError
from backend.tenant.service import tenant_conn


PHASE = "2H-A8"
TOOL_NAME = "inventory.media"
TOOL_VERSION = "property-media-v1"

MAX_PROPERTIES = 3
MAX_MEDIA_PER_PROPERTY = 12


def is_media_request(
    message: str,
) -> bool:
    """
    Detect explicit requests for property media.

    This does not use the LLM and therefore cannot hallucinate
    a media action.
    """
    text = re.sub(
        r"\s+",
        " ",
        str(message or "").strip().lower(),
    )

    if not text:
        return False

    patterns = [
        r"\b(show|send|see|view|open)\b.*\b(image|images|photo|photos|picture|pictures|media)\b",
        r"\b(image|images|photo|photos|picture|pictures|media)\b.*\b(show|send|see|view|open)\b",
        r"\b(show|send|see|view|open)\b.*\b(video|videos|floorplan|floorplans|brochure|brochures|document|documents)\b",
        r"\b(video|videos|floorplan|floorplans|brochure|brochures|document|documents)\b",
        r"\bmore\s+(photos|images|pictures|media)\b",
        r"\bphotos?\s+of\s+(this|that|it|the\s+first|the\s+second|the\s+third)\b",
        r"\bpictures?\s+of\s+(this|that|it|the\s+first|the\s+second|the\s+third)\b",
    ]

    return any(
        re.search(
            pattern,
            text,
            flags=re.IGNORECASE,
        )
        for pattern in patterns
    )


def requested_media_type(
    message: str,
) -> str | None:
    text = str(
        message or ""
    ).lower()

    if re.search(
        r"\b(video|videos)\b",
        text,
    ):
        return "VIDEO"

    if re.search(
        r"\b(floorplan|floorplans|floor\s+plan|floor\s+plans)\b",
        text,
    ):
        return "FLOORPLAN"

    if re.search(
        r"\b(brochure|brochures)\b",
        text,
    ):
        return "BROCHURE"

    if re.search(
        r"\b(document|documents|pdf|pdfs)\b",
        text,
    ):
        return "PDF"

    if re.search(
        r"\b(image|images|photo|photos|picture|pictures|media)\b",
        text,
    ):
        # Client behavior: when a customer asks to see the property's
        # pictures/media, return the complete media set for that property
        # so the UI can show image(s), video(s), floorplan(s), brochure(s),
        # and document(s) together.
        return None

    return None



def _json_safe(
    value: Any,
) -> Any:
    """
    Convert PostgreSQL/psycopg values into objects that are safe for
    json.dumps(), FastAPI responses, and brain_messages.metadata.
    """
    if isinstance(
        value,
        Decimal,
    ):
        if value == value.to_integral_value():
            return int(
                value
            )

        return float(
            value
        )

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
                _json_safe(
                    item
                )
            for key, item
            in value.items()
        }

    if isinstance(
        value,
        (list, tuple, set),
    ):
        return [
            _json_safe(
                item
            )
            for item in value
        ]

    return value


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


def last_property_ids(
    state: dict[str, Any],
) -> list[str]:
    system = _system_state(
        state
    )

    ids = (
        system.get(
            "last_shown_property_ids"
        )
        or state.get(
            "last_shown_property_ids"
        )
        or []
    )

    if not isinstance(
        ids,
        list,
    ):
        return []

    return [
        str(item)
        for item in ids
        if item
    ]


def _ordinal_index(
    message: str,
) -> int | None:
    text = str(
        message or ""
    ).lower()

    if re.search(
        r"\b(first|1st|number\s*1|option\s*1)\b",
        text,
    ):
        return 0

    if re.search(
        r"\b(second|2nd|number\s*2|option\s*2)\b",
        text,
    ):
        return 1

    if re.search(
        r"\b(third|3rd|number\s*3|option\s*3)\b",
        text,
    ):
        return 2

    return None


def select_property_ids(
    state: dict[str, Any],
    message: str,
) -> list[str]:
    ids = last_property_ids(
        state
    )

    if not ids:
        return []

    ordinal = _ordinal_index(
        message
    )

    if (
        ordinal is not None
        and ordinal < len(
            ids
        )
    ):
        return [
            ids[
                ordinal
            ]
        ]

    # "this / that / it" strongly refers to a single previously
    # discussed option. Use the first ranked result.
    text = str(
        message or ""
    ).lower()

    if re.search(
        r"\b(this|that|it)\b",
        text,
    ):
        return [
            ids[0]
        ]

    return ids[
        :MAX_PROPERTIES
    ]


def _media_query(
    property_ids: list[str],
    media_type: str | None,
):
    clauses = [
        "pm.property_id = ANY(%s::uuid[])"
    ]

    params: list[Any] = [
        property_ids
    ]

    if media_type:
        clauses.append(
            "pm.media_type = %s"
        )

        params.append(
            media_type
        )

    return (
        " AND ".join(
            clauses
        ),
        params,
    )


def fetch_property_media(
    tenant: dict[str, Any],
    property_ids: list[str],
    *,
    media_type: str | None = None,
) -> dict[str, Any]:
    if not property_ids:
        return _json_safe({
            "tool": TOOL_NAME,
            "version": TOOL_VERSION,
            "source": "property_media",
            "filters": {
                "property_ids": [],
                "media_type": media_type,
            },
            "total_count": 0,
            "returned_count": 0,
            "properties": [],
            "media_count": 0,
        })

    where_sql, params = _media_query(
        property_ids,
        media_type,
    )

    with tenant_conn(
        tenant
    ) as conn:
        property_rows = conn.execute(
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
                currency
            FROM properties
            WHERE id = ANY(%s::uuid[])
              AND status = 'ACTIVE'
            """,
            (
                property_ids,
            ),
        ).fetchall()

        media_rows = conn.execute(
            f"""
            SELECT
                pm.id,
                pm.property_id,
                pm.media_type,
                pm.file_url,
                pm.caption,
                pm.display_order
            FROM property_media pm
            WHERE {where_sql}
            ORDER BY
                pm.property_id,
                pm.display_order,
                pm.created_at,
                pm.id
            """,
            tuple(
                params
            ),
        ).fetchall()

    properties_by_id = {
        str(row["id"]):
            _json_safe(
                dict(row)
            )
        for row in property_rows
    }

    grouped: dict[
        str,
        list[
            dict[str, Any]
        ]
    ] = {
        str(property_id): []
        for property_id in property_ids
    }

    for row in media_rows:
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
        ) >= MAX_MEDIA_PER_PROPERTY:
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

    properties = []

    for property_id in property_ids:
        item = properties_by_id.get(
            str(property_id)
        )

        if not item:
            continue

        media = grouped.get(
            str(property_id),
            [],
        )

        item = dict(
            item
        )

        item[
            "id"
        ] = str(
            item[
                "id"
            ]
        )

        item[
            "media"
        ] = media

        item[
            "media_count"
        ] = len(
            media
        )

        item[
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

        properties.append(
            item
        )

    media_count = sum(
        item[
            "media_count"
        ]
        for item
        in properties
    )

    return _json_safe({
        "tool":
            TOOL_NAME,

        "version":
            TOOL_VERSION,

        "source":
            "property_media",

        "filters": {
            "property_ids":
                property_ids,

            "media_type":
                media_type,
        },

        "requested_media_type":
            media_type,

        "total_count":
            media_count,

        "returned_count":
            len(
                properties
            ),

        "properties":
            properties,

        "media_count":
            media_count,
    })


def build_ui_payload(
    result: dict[str, Any],
    *,
    kind: str = "property_media",
) -> dict[str, Any]:
    cards = []

    for item in (
        result.get(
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
            kind,

        "cards":
            cards,

        "count":
            len(
                cards
            ),
    }



def _clean_model_reply(
    raw: str,
) -> str:
    text = str(
        raw or ""
    ).strip()

    text = re.sub(
        r"<think\b[^>]*>.*?</think>",
        "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    ).strip()

    if text.startswith("```"):
        text = re.sub(
            r"^```(?:json)?",
            "",
            text,
            flags=re.IGNORECASE,
        )

        text = re.sub(
            r"```$",
            "",
            text,
        ).strip()

    try:
        parsed = json.loads(
            text
        )

        if isinstance(
            parsed,
            dict,
        ):
            value = str(
                parsed.get(
                    "reply"
                )
                or ""
            ).strip()

            if value:
                return value

    except (
        json.JSONDecodeError,
        TypeError,
        ValueError,
    ):
        pass

    return ""


def _media_reply_prompt(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    result: dict[str, Any],
) -> str:
    public_properties = []

    for item in (
        result.get(
            "properties"
        )
        or []
    ):
        public_properties.append({
            "reference_number":
                item.get(
                    "reference_number"
                ),

            "title":
                item.get(
                    "title"
                ),

            "area":
                item.get(
                    "area"
                ),

            "media_count":
                item.get(
                    "media_count"
                ),

            "media_types":
                sorted({
                    str(
                        media_item.get(
                            "media_type"
                        )
                        or ""
                    )
                    for media_item
                    in (
                        item.get(
                            "media"
                        )
                        or []
                    )
                    if media_item.get(
                        "media_type"
                    )
                }),
        })

    return f"""
You are the real customer-facing AgentOS AI assistant for:
{tenant.get('business_name')}

Channel:
Inbound Website Chat

The deterministic AgentOS media tool has already selected the real
property/properties and fetched their actual media.

Customer message:
{customer_message}

Remembered customer context:
{json.dumps(
    state,
    ensure_ascii=False,
    default=str,
)}

Grounded media result:
{json.dumps(
    public_properties,
    ensure_ascii=False,
    default=str,
)}

Write the next natural conversational reply.

IMPORTANT:
- You are the conversational Brain. Sound human and context-aware.
- The tool handles data/actions; you handle language and conversation.
- Do not sound like a workflow or automation.
- Do not repeat qualification questions already answered.
- Do not invent properties, images, URLs, prices or media.
- If media exists, briefly tell the customer it is shown below.
- If the customer asked for a specific media type, acknowledge that.
- If there is no requested media, say so naturally and continue helpfully.
- Keep it concise: normally 1-2 sentences.
- Do not expose internal tools, JSON, state, IDs or implementation details.
- No reasoning and no <think> tags.

Return ONLY:
{{
  "reply": "natural customer-facing response"
}}
""".strip()


def grounded_media_reply(
    *,
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
    result: dict[str, Any],
) -> dict[str, Any]:
    fallback = media_reply(
        result
    )

    anonymous_user = {
        "id":
            None,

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
            _media_reply_prompt(
                tenant=tenant,
                state=state,
                customer_message=
                    customer_message,
                result=result,
            ),
            structured=True,
            max_tokens=140,
            temperature=0.35,
        )

        reply = _clean_model_reply(
            raw
        )

        if reply:
            return {
                "reply":
                    reply,

                "reply_source":
                    "ai_grounded_media",

                "provider":
                    context.provider.provider_name,

                "model":
                    context.provider.model_name,
            }

    except (
        AIProviderError,
        ValueError,
    ):
        pass

    return {
        "reply":
            fallback,

        "reply_source":
            "deterministic_media_fallback",

        "provider":
            None,

        "model":
            None,
    }



def media_reply(
    result: dict[str, Any],
) -> str:
    properties = (
        result.get(
            "properties"
        )
        or []
    )

    if not properties:
        return (
            "I don't have a previously shown property to display media for yet. "
            "Tell me what kind of property you're looking for first."
        )

    media_count = int(
        result.get(
            "media_count"
        )
        or 0
    )

    media_type = (
        result.get(
            "requested_media_type"
        )
    )

    if media_count == 0:
        if media_type:
            return (
                "I found the property, but there are no "
                f"{media_type.lower()} files attached to it right now."
            )

        return (
            "I found the property, but it doesn't have any media attached yet."
        )

    if len(
        properties
    ) == 1:
        title = str(
            properties[0].get(
                "title"
            )
            or "the property"
        )

        return (
            f"Of course. Here are the available media files for {title}."
        )

    return (
        "Of course. Here are the available media files for the properties "
        "I just showed you."
    )


def handle_media_request(
    tenant: dict[str, Any],
    state: dict[str, Any],
    customer_message: str,
) -> dict[str, Any]:
    ids = select_property_ids(
        state,
        customer_message,
    )

    media_type = requested_media_type(
        customer_message
    )

    result = fetch_property_media(
        tenant,
        ids,
        media_type=media_type,
    )

    reply_result = grounded_media_reply(
        tenant=tenant,
        state=state,
        customer_message=
            customer_message,
        result=result,
    )

    return {
        "executed_action":
            "SHOW_PROPERTY_MEDIA",

        "tool_result":
            result,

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
            TOOL_VERSION,

        "ui_payload":
            build_ui_payload(
                result,
                kind="property_media",
            ),
    }
