from __future__ import annotations

from decimal import Decimal
from typing import Any

from backend.tenant.service import tenant_conn


def _number(value: Any):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def search_real_estate_inventory(
    tenant: dict[str, Any],
    criteria: dict[str, Any],
    limit: int = 5,
) -> dict[str, Any]:
    clauses = ["status='ACTIVE'"]
    params: list[Any] = []

    purpose = str(criteria.get("purpose") or criteria.get("intent") or "").upper()
    if purpose == "BUY":
        purpose = "SALE"

    if purpose in {"SALE", "RENT"}:
        clauses.append("purpose=%s")
        params.append(purpose)

    area = str(criteria.get("area") or "").strip()
    if area:
        clauses.append(
            "(area ILIKE %s OR community ILIKE %s OR building ILIKE %s)"
        )
        term = f"%{area}%"
        params.extend([term, term, term])

    property_type = str(criteria.get("property_type") or "").strip()
    if property_type:
        clauses.append("property_type ILIKE %s")
        params.append(property_type)

    bedrooms = criteria.get("bedrooms")
    if bedrooms not in (None, ""):
        try:
            clauses.append("bedrooms=%s")
            params.append(int(bedrooms))
        except Exception:
            pass

    furnishing = str(criteria.get("furnishing") or "").strip()
    if furnishing:
        clauses.append("furnishing ILIKE %s")
        params.append(furnishing)

    budget_min = _number(criteria.get("budget_min"))
    budget_max = _number(criteria.get("budget_max"))

    if budget_min is not None:
        clauses.append("price >= %s")
        params.append(budget_min)

    if budget_max is not None:
        clauses.append("price <= %s")
        params.append(budget_max)

    safe_limit = max(1, min(int(limit or 5), 10))
    params.append(safe_limit)

    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            f"""
            SELECT
                id,reference_number,title,description,purpose,property_type,
                area,community,building,bedrooms,bathrooms,price,currency,
                size,size_unit,furnishing,status,agent_name,agent_phone
            FROM properties
            WHERE {' AND '.join(clauses)}
            ORDER BY updated_at DESC, created_at DESC
            LIMIT %s
            """,
            tuple(params),
        ).fetchall()

    return {
        "matches": [dict(row) for row in rows],
        "criteria": criteria,
    }
