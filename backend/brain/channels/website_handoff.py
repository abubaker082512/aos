"""Validated tenant-scoped contact and viewing persistence.

All writes must be confirmed by RETURNING; never report completion otherwise.
"""
from __future__ import annotations
import re
from typing import Any
from backend.tenant.service import tenant_conn


def _phone(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    if not 7 <= len(digits) <= 15:
        return None
    return ("+" if value.strip().startswith("+") else "") + digits


def save_contact(tenant: dict[str, Any], lead_id: str | None, *, phone: str | None = None,
                 whatsapp: str | None = None) -> bool:
    """Return True only if both requested updates were persisted and verified."""
    if not lead_id or (phone is None and whatsapp is None):
        return False
    phone_value = _phone(phone)
    whatsapp_value = _phone(whatsapp)
    if (phone is not None and not phone_value) or (whatsapp is not None and not whatsapp_value):
        return False
    with tenant_conn(tenant) as conn:
        row = conn.execute("""UPDATE leads SET
            phone=COALESCE(%s, phone),
            whatsapp_phone=COALESCE(%s, whatsapp_phone),
            updated_at=NOW()
            WHERE id=%s AND status='ACTIVE'
            RETURNING phone, whatsapp_phone""", (phone_value, whatsapp_value, lead_id)).fetchone()
    if not row:
        return False
    return ((phone_value is None or _phone(row["phone"]) == phone_value)
            and (whatsapp_value is None or _phone(row["whatsapp_phone"]) == whatsapp_value))


def save_request(tenant: dict[str, Any], *, lead_id: str | None, kind: str,
                 property_id: str | None = None, preferred_time: str | None = None) -> str | None:
    """Idempotent while a matching request is pending, to resist retries/double clicks."""
    if not lead_id or kind not in ("VIEWING", "PROPERTY_FOLLOWUP"):
        return None
    if kind == "VIEWING" and not property_id:
        return None  # never record a property-specific viewing without selection
    with tenant_conn(tenant) as conn:
        existing = conn.execute("""SELECT id FROM brain_agent_requests
            WHERE lead_id=%s AND request_type=%s
              AND property_id IS NOT DISTINCT FROM %s
              AND status='PENDING' ORDER BY created_at DESC LIMIT 1""",
            (lead_id, kind, property_id)).fetchone()
        if existing:
            row = conn.execute("""UPDATE brain_agent_requests
                SET preferred_time_text=COALESCE(%s,preferred_time_text), updated_at=NOW()
                WHERE id=%s RETURNING id""", ((preferred_time or "")[:300] or None, existing["id"])).fetchone()
        else:
            row = conn.execute("""INSERT INTO brain_agent_requests
                (lead_id, property_id, request_type, preferred_time_text)
                SELECT %s,p.id,%s,%s FROM (SELECT 1) src
                LEFT JOIN properties p ON p.id=%s
                WHERE EXISTS(SELECT 1 FROM leads WHERE id=%s AND status='ACTIVE')
                AND (%s <> 'VIEWING' OR p.id IS NOT NULL)
                RETURNING id""", (lead_id,kind,(preferred_time or "")[:300] or None,
                                  property_id,lead_id,kind)).fetchone()
    return str(row["id"]) if row else None
