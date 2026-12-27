from __future__ import annotations
import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
import psycopg
from backend.tenant.service import tenant_conn

ALLOWED_STATUSES = {"ACTIVE", "INACTIVE", "SOLD", "RENTED", "DRAFT", "ARCHIVED"}
ALLOWED_PURPOSES = {"SALE", "RENT"}


def _text(value: Any, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    return value[:max_len] if max_len else value


def _int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError("Bedrooms must be a whole number.")
    if parsed < 0:
        raise ValueError("Bedrooms cannot be negative.")
    return parsed


def _decimal(value: Any, field: str) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a valid number.")
    if parsed < 0:
        raise ValueError(f"{field} cannot be negative.")
    return parsed


def _coordinate(
    value: Any,
    field: str,
    minimum: Decimal,
    maximum: Decimal,
    *,
    required: bool,
) -> Decimal | None:
    if value in (None, ""):
        if required:
            raise ValueError(
                f"{field} is required."
            )

        return None

    try:
        parsed = Decimal(
            str(
                value
            )
        )
    except (
        InvalidOperation,
        TypeError,
        ValueError,
    ):
        raise ValueError(
            f"{field} must be a valid number."
        )

    if (
        parsed < minimum
        or parsed > maximum
    ):
        raise ValueError(
            f"{field} must be between "
            f"{minimum} and {maximum}."
        )

    return parsed


def normalize_property(data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}

    def add(name: str, value: Any):
        if not partial or name in data:
            out[name] = value

    if not partial or "reference_number" in data:
        ref = _text(data.get("reference_number"), 120)
        if not ref:
            raise ValueError("Reference number is required.")
        add("reference_number", ref)

    if not partial or "title" in data:
        title = _text(data.get("title"), 240)
        if not title:
            raise ValueError("Property title is required.")
        add("title", title)

    if not partial or "property_type" in data:
        property_type = _text(data.get("property_type"), 80)
        if not property_type:
            raise ValueError("Property type is required.")
        add("property_type", property_type)

    if not partial or "purpose" in data:
        purpose = (_text(data.get("purpose"), 20) or "SALE").upper()
        if purpose not in ALLOWED_PURPOSES:
            raise ValueError("Purpose must be SALE or RENT.")
        add("purpose", purpose)

    if not partial or "status" in data:
        status = (_text(data.get("status"), 30) or "ACTIVE").upper()
        if status not in ALLOWED_STATUSES:
            raise ValueError("Invalid property status.")
        add("status", status)

    text_fields = {
        "description": None,
        "area": 160,
        "community": 160,
        "building": 160,
        "currency": 12,
        "size_unit": 20,
        "furnishing": 40,
        "agent_name": 160,
        "agent_phone": 60,
    }
    for field, max_len in text_fields.items():
        if partial and field not in data:
            continue
        value = _text(data.get(field), max_len)
        if field == "currency":
            value = (value or "AED").upper()
        if field == "size_unit":
            value = value or "sqft"
        out[field] = value

    if not partial or "bedrooms" in data:
        out["bedrooms"] = _int(data.get("bedrooms"))
    if not partial or "bathrooms" in data:
        out["bathrooms"] = _decimal(data.get("bathrooms"), "Bathrooms")
    if not partial or "price" in data:
        out["price"] = _decimal(data.get("price"), "Price")
    if not partial or "size" in data:
        out["size"] = _decimal(data.get("size"), "Size")
    if not partial or "latitude" in data:
        out["latitude"] = _coordinate(
            data.get(
                "latitude"
            ),
            "Latitude",
            Decimal("-90"),
            Decimal("90"),
            required=True,
        )

    if not partial or "longitude" in data:
        out["longitude"] = _coordinate(
            data.get(
                "longitude"
            ),
            "Longitude",
            Decimal("-180"),
            Decimal("180"),
            required=True,
        )

    return out


# def list_properties(
#     tenant: dict[str, Any],
#     *,
#     q: str | None = None,
#     status: str | None = None,
#     purpose: str | None = None,
#     property_type: str | None = None,
#     area: str | None = None,
#     limit: int = 200,
# ) -> list[dict[str, Any]]:
#     clauses = ["status <> 'ARCHIVED'"]
#     params: list[Any] = []

#     if q:
#         clauses.append("(reference_number ILIKE %s OR title ILIKE %s OR area ILIKE %s OR community ILIKE %s OR building ILIKE %s)")
#         like = f"%{q.strip()}%"
#         params.extend([like] * 5)
#     if status:
#         clauses.append("properties.status = %s")
#         params.append(status.upper())
#     if purpose:
#         clauses.append("properties.purpose = %s")
#         params.append(purpose.upper())
#     if property_type:
#         clauses.append("LOWER(property_type) = LOWER(%s)")
#         params.append(property_type)
#     if area:
#         clauses.append("area ILIKE %s")
#         params.append(f"%{area.strip()}%")

#     params.append(max(1, min(limit, 500)))
#     query = f"""
#         SELECT id, reference_number, title, purpose, property_type, area, community,
#                building, bedrooms, bathrooms, price, currency, size, size_unit,
#                furnishing, status, agent_name, agent_phone, created_at, updated_at
#         FROM properties
#         WHERE {' AND '.join(clauses)}
#         ORDER BY updated_at DESC, created_at DESC
#         LIMIT %s
#     """
#     with tenant_conn(tenant) as conn:
#         return list(conn.execute(query, tuple(params)).fetchall())


def get_property(
    tenant: dict[str, Any],
    property_id: str,
) -> dict[str, Any] | None:

    with tenant_conn(tenant) as conn:

        row = conn.execute(
            """
            SELECT
                id,
                reference_number,
                title,
                description,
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
                agent_name,
                agent_phone,
                latitude,
                longitude,
                source,
                updated_by,
                (SELECT full_name FROM tenant_users WHERE id = properties.updated_by) AS updated_by_name,
                COALESCE(
                    NULLIF((SELECT full_name FROM tenant_users WHERE id = properties.created_by), ''),
                    NULLIF(properties.agent_name, ''),
                    'System / Import'
                ) AS uploaded_by_name,
                created_at,
                updated_at
            FROM properties
            WHERE id = %s
            LIMIT 1
            """,
            (
                property_id,
            ),
        ).fetchone()

        if not row:
            return None

        media_rows = conn.execute(
            """
            SELECT
                id,
                property_id,
                media_type,
                file_url,
                caption,
                display_order,
                created_at
            FROM property_media
            WHERE property_id = %s
            ORDER BY
                display_order,
                created_at,
                id
            """,
            (
                property_id,
            ),
        ).fetchall()

    result = dict(
        row
    )

    result[
        "media"
    ] = [
        dict(
            media
        )
        for media in media_rows
    ]

    result[
        "media_count"
    ] = len(
        result[
            "media"
        ]
    )

    return result


def create_property(
    tenant: dict[str, Any],
    user_id: str,
    data: dict[str, Any]
) -> dict[str, Any]:

    values = normalize_property(data)

    columns = list(values.keys()) + ["created_by"]
    params = list(values.values()) + [user_id]

    placeholders = ",".join(["%s"] * len(columns))

    query = f"""
        INSERT INTO properties (
            {",".join(columns)}
        )
        VALUES (
            {placeholders}
        )
        RETURNING id
    """

    try:
        with tenant_conn(tenant) as conn:

            row = conn.execute(
                query,
                tuple(params)
            ).fetchone()

            if not row:
                raise RuntimeError(
                    "Property insert did not return an ID."
                )

            property_id = row["id"]

            conn.execute(
                """
                INSERT INTO tenant_audit_logs(
                    user_id,
                    action,
                    details
                )
                VALUES(
                    %s,
                    'PROPERTY_CREATED',
                    %s::jsonb
                )
                """,
                (
                    user_id,
                    json.dumps({
                        "property_id": str(property_id),
                        "reference_number":
                            values["reference_number"]
                    })
                )
            )

        return get_property(
            tenant,
            str(property_id)
        )

    except psycopg.errors.UniqueViolation as exc:
        raise ValueError(
            "A property with this reference number already exists."
        ) from exc

    except Exception:
        raise


def update_property(tenant: dict[str, Any], user_id: str, property_id: str, data: dict[str, Any]) -> dict[str, Any]:
    current = get_property(tenant, property_id)
    if not current:
        raise ValueError("Property not found.")

    # The assigned agent is immutable after creation; enforce it server-side.
    editable_data = {key: value for key, value in data.items() if key != "agent_name"}
    values = normalize_property(editable_data, partial=True)
    if not values:
        return current

    assignments = [f"{column} = %s" for column in values]
    params = list(values.values()) + [user_id, property_id]

    with tenant_conn(tenant) as conn:
        try:
            conn.execute(
                f"UPDATE properties SET {', '.join(assignments)}, updated_by=%s::uuid, updated_at=NOW() WHERE id=%s",
                tuple(params),
            )
        except Exception as exc:
            if "uq_properties_reference" in str(exc) or "reference_number" in str(exc).lower():
                raise ValueError("A property with this reference number already exists.") from exc
            raise
        conn.execute(
    """
    INSERT INTO tenant_audit_logs(
        user_id,
        action,
        details
    )
    VALUES(
        %s,
        'PROPERTY_UPDATED',
        %s::jsonb
    )
    """,
    (
        user_id,
        json.dumps({
            "property_id": str(property_id)
        })
    )
)
    return get_property(tenant, property_id)


def archive_property(tenant: dict[str, Any], user_id: str, property_id: str) -> None:
    if not get_property(tenant, property_id):
        raise ValueError("Property not found.")
    with tenant_conn(tenant) as conn:
        conn.execute("UPDATE properties SET status='ARCHIVED', updated_at=NOW() WHERE id=%s", (property_id,))
        conn.execute(
    """
    INSERT INTO tenant_audit_logs(
        user_id,
        action,
        details
    )
    VALUES(
        %s,
        'PROPERTY_ARCHIVED',
        %s::jsonb
    )
    """,
    (
        user_id,
        json.dumps({
            "property_id": str(property_id)
        })
    )
)

def list_properties(
    tenant: dict[str, Any],
    *,
    q: str | None = None,
    status: str | None = None,
    purpose: str | None = None,
    property_type: str | None = None,
    area: str | None = None,
    created_by: str | None = None,
    uploader: str | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:

    clauses = [
        "properties.status <> 'ARCHIVED'"
    ]

    params: list[Any] = []

    if q:
        search = f"%{q.strip()}%"

        clauses.append(
            """
            (
                properties.reference_number ILIKE %s
                OR properties.title ILIKE %s
                OR properties.area ILIKE %s
                OR properties.community ILIKE %s
                OR properties.building ILIKE %s
            )
            """
        )

        params.extend([
            search,
            search,
            search,
            search,
            search
        ])

    if status:
        clauses.append("properties.status = %s")
        params.append(status.upper())

    if purpose:
        clauses.append("properties.purpose = %s")
        params.append(purpose.upper())

    if property_type:
        clauses.append(
            "LOWER(properties.property_type) = LOWER(%s)"
        )
        params.append(property_type)

    if area:
        clauses.append("properties.area ILIKE %s")
        params.append(f"%{area.strip()}%")

    if created_by:
        clauses.append("properties.created_by = %s")
        params.append(created_by)
    if uploader:
        clauses.append("COALESCE(NULLIF(uploader.full_name, ''), NULLIF(properties.agent_name, ''), 'System / Import') = %s")
        params.append(uploader)

    if created_from:
        clauses.append("properties.created_at::date >= %s")
        params.append(created_from)
    if created_to:
        clauses.append("properties.created_at::date <= %s")
        params.append(created_to)

    safe_limit = max(
        1,
        min(int(limit or 200), 500)
    )

    params.append(safe_limit)

    query = f"""
        SELECT
            properties.id,
            properties.reference_number,
            properties.title,
            properties.description,

            properties.purpose,
            properties.property_type,

            properties.area,
            properties.community,
            properties.building,

            properties.bedrooms,
            properties.bathrooms,

            properties.price,
            properties.currency,

            properties.size,
            properties.size_unit,

            properties.furnishing,
            properties.status,

            properties.agent_name,
            properties.agent_phone,

            properties.latitude,
            properties.longitude,

            properties.source,
            properties.created_by,
            properties.updated_by,
            COALESCE(NULLIF(editor.full_name, ''), '-') AS updated_by_name,
            COALESCE(NULLIF(uploader.full_name, ''), NULLIF(properties.agent_name, ''), 'System / Import') AS uploaded_by_name,

            (
                SELECT COUNT(*)::int
                FROM property_media pm
                WHERE pm.property_id = properties.id
            ) AS media_count,

            properties.created_at,
            properties.updated_at

        FROM properties
        LEFT JOIN tenant_users uploader
            ON uploader.id = properties.created_by
        LEFT JOIN tenant_users editor
            ON editor.id = properties.updated_by

        WHERE {" AND ".join(clauses)}

        ORDER BY
            properties.created_at DESC,
            properties.updated_at DESC

        LIMIT %s
    """

    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            query,
            tuple(params)
        ).fetchall()

    return list(rows)




def list_property_uploaders(tenant: dict[str, Any]) -> list[dict[str, Any]]:
    """Same displayed uploader names as listing; supports imported/legacy properties."""
    query = """
        SELECT DISTINCT
            COALESCE(NULLIF(uploader.full_name, ''), NULLIF(properties.agent_name, ''), 'System / Import') AS name
        FROM properties
        LEFT JOIN tenant_users uploader ON uploader.id = properties.created_by
        WHERE properties.status <> 'ARCHIVED'
        ORDER BY name
    """
    with tenant_conn(tenant) as conn:
        rows = conn.execute(query).fetchall()
    return [{"name": row["name"]} for row in rows if row["name"]]


def property_stats(
    tenant: dict[str, Any]
) -> dict[str, int]:

    with tenant_conn(tenant) as conn:

        row = conn.execute(
            """
            SELECT

                COUNT(*) FILTER (
                    WHERE status <> 'ARCHIVED'
                ) AS total,

                COUNT(*) FILTER (
                    WHERE status = 'ACTIVE'
                ) AS active,

                COUNT(*) FILTER (
                    WHERE status = 'DRAFT'
                ) AS draft,

                COUNT(*) FILTER (
                    WHERE status IN (
                        'SOLD',
                        'RENTED'
                    )
                ) AS closed

            FROM properties
            """
        ).fetchone()

    return {
        "total": int(row["total"] or 0),
        "active": int(row["active"] or 0),
        "draft": int(row["draft"] or 0),
        "closed": int(row["closed"] or 0),
    }
# def property_stats(tenant: dict[str, Any]) -> dict[str, int]:
#     with tenant_conn(tenant) as conn:
#         row = conn.execute(
#             """
#             SELECT
#                 COUNT(*) FILTER (WHERE status <> 'ARCHIVED') AS total,
#                 COUNT(*) FILTER (WHERE status = 'ACTIVE') AS active,
#                 COUNT(*) FILTER (WHERE status = 'DRAFT') AS draft,
#                 COUNT(*) FILTER (WHERE status IN ('SOLD','RENTED')) AS closed
#             FROM properties
#             """
#         ).fetchone()
#     return {key: int(row[key] or 0) for key in ("total", "active", "draft", "closed")}
