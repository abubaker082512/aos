from __future__ import annotations

from decimal import Decimal
from typing import Any
from urllib.parse import quote

from backend.tenant.service import tenant_conn


TOOL_NAME = "property.location"
TOOL_VERSION = "property-location-v1"


class PropertyLocationError(RuntimeError):
    pass


def _float(value: Any) -> float | None:
    if value in (None, ""):
        return None

    if isinstance(value, Decimal):
        return float(value)

    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _osm_urls(
    latitude: float,
    longitude: float,
) -> dict[str, str]:
    """
    Build exact-coordinate Google Maps URLs.

    The function name is retained for backward compatibility with the existing
    location module, but returned URLs now use Google Maps as requested.
    No geocoded/street address is invented; both links use the exact stored
    latitude/longitude from the tenant DB.
    """
    coordinate = (
        f"{latitude:.7f},{longitude:.7f}"
    )

    embed_url = (
        "https://www.google.com/maps"
        f"?q={quote(coordinate, safe=',.-')}"
        "&z=17"
        "&output=embed"
    )

    open_url = (
        "https://www.google.com/maps/search/"
        f"?api=1&query={quote(coordinate, safe=',.-')}"
    )

    return {
        "embed_url":
            embed_url,

        "open_url":
            open_url,
    }



def fetch_property_location(
    tenant: dict[str, Any],
    property_id: str,
) -> dict[str, Any]:
    with tenant_conn(
        tenant
    ) as conn:
        row = conn.execute(
            """
            SELECT
                id,
                reference_number,
                title,
                area,
                community,
                building,
                latitude,
                longitude,
                status
            FROM properties
            WHERE id=%s
            LIMIT 1
            """,
            (
                property_id,
            ),
        ).fetchone()

    if not row:
        raise PropertyLocationError(
            "Property location was not found."
        )

    latitude = _float(
        row.get(
            "latitude"
        )
    )

    longitude = _float(
        row.get(
            "longitude"
        )
    )

    if (
        latitude is None
        or longitude is None
    ):
        raise PropertyLocationError(
            "This property does not have map coordinates yet."
        )

    urls = _osm_urls(
        latitude,
        longitude,
    )

    return {
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "property": {
            "id":
                str(
                    row["id"]
                ),

            "reference_number":
                row.get(
                    "reference_number"
                ),

            "title":
                row.get(
                    "title"
                ),

            "area":
                row.get(
                    "area"
                ),

            "community":
                row.get(
                    "community"
                ),

            "building":
                row.get(
                    "building"
                ),

            "latitude":
                latitude,

            "longitude":
                longitude,

            "status":
                row.get(
                    "status"
                ),

            **urls,
        },
    }



def fetch_properties_locations(
    tenant: dict[str, Any],
    property_ids: list[str],
) -> dict[str, Any]:
    clean_ids = [
        str(item).strip()
        for item in property_ids
        if str(item).strip()
    ]

    if not clean_ids:
        return {
            "tool": TOOL_NAME,
            "version": TOOL_VERSION,
            "properties": [],
            "count": 0,
            "error": "No grounded property is selected.",
        }

    with tenant_conn(
        tenant
    ) as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                reference_number,
                title,
                area,
                community,
                building,
                latitude,
                longitude,
                status
            FROM properties
            WHERE id = ANY(%s::uuid[])
            """,
            (
                clean_ids,
            ),
        ).fetchall()

    by_id = {
        str(row["id"]):
            row
        for row in rows
    }

    properties = []

    for property_id in clean_ids:
        row = by_id.get(
            property_id
        )

        if not row:
            continue

        latitude = _float(
            row.get("latitude")
        )

        longitude = _float(
            row.get("longitude")
        )

        if (
            latitude is None
            or longitude is None
        ):
            continue

        urls = _osm_urls(
            latitude,
            longitude,
        )

        properties.append({
            "id": str(row["id"]),
            "reference_number": row.get("reference_number"),
            "title": row.get("title"),
            "area": row.get("area"),
            "community": row.get("community"),
            "building": row.get("building"),
            "latitude": latitude,
            "longitude": longitude,
            "status": row.get("status"),
            **urls,
        })

    return {
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "properties": properties,
        "count": len(properties),
        "requested_property_ids": clean_ids,
    }



def build_ui_payload(
    result: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if not isinstance(
        result,
        dict,
    ):
        return None

    properties = []

    single = result.get(
        "property"
    )

    if isinstance(
        single,
        dict,
    ):
        properties.append(
            single
        )

    multi = result.get(
        "properties"
    )

    if isinstance(
        multi,
        list,
    ):
        properties.extend(
            item
            for item in multi
            if isinstance(
                item,
                dict,
            )
        )

    seen = set()
    cards = []

    for item in properties:
        property_id = str(
            item.get("id")
            or ""
        )

        if (
            property_id
            and property_id in seen
        ):
            continue

        if property_id:
            seen.add(
                property_id
            )

        if (
            item.get("latitude") is None
            or item.get("longitude") is None
        ):
            continue

        cards.append({
            "id": item.get("id"),
            "reference_number": item.get("reference_number"),
            "title": item.get("title"),
            "area": item.get("area"),
            "community": item.get("community"),
            "building": item.get("building"),
            "latitude": item.get("latitude"),
            "longitude": item.get("longitude"),
            "embed_url": item.get("embed_url"),
            "open_url": item.get("open_url"),
        })

    if not cards:
        return None

    return {
        "kind": "property_location",
        "count": len(cards),
        "cards": cards,
    }



def location_reply(
    result: dict[str, Any] | None,
) -> str:
    if not isinstance(
        result,
        dict,
    ):
        return (
            "I couldn't load the stored map location."
        )

    single = result.get(
        "property"
    )

    if isinstance(
        single,
        dict,
    ):
        title = str(
            single.get("title")
            or single.get("reference_number")
            or "the property"
        )

        return (
            f"Here is the exact stored map location for {title}. "
            "You can open the map below for the full location."
        )

    properties = (
        result.get("properties")
        if isinstance(
            result.get("properties"),
            list,
        )
        else []
    )

    if len(properties) == 1:
        item = properties[0]

        title = str(
            item.get("title")
            or item.get("reference_number")
            or "the property"
        )

        return (
            f"Here is the exact stored map location for {title}. "
            "You can open the map below."
        )

    if len(properties) > 1:
        return (
            f"Here are the stored map locations for the "
            f"{len(properties)} properties currently in context. "
            "Open either map for the exact coordinates."
        )

    error = str(
        result.get("error")
        or ""
    ).strip()

    if error:
        return error

    return (
        "I couldn't load a stored map location for the current property."
    )

