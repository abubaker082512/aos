from __future__ import annotations

import json
import re
from typing import Any

from backend.tenant.service import tenant_conn


PHASE = "2H-A5"
CONTACT_VERSION = "website-contact-v1"

CONTACT_NOT_REQUESTED = "NOT_REQUESTED"
CONTACT_REQUESTED = "REQUESTED"
CONTACT_CAPTURED = "CAPTURED"
CONTACT_LINKED = "LINKED"

_LEAD_STAGE_ORDER = {
    "NEW": 10,
    "CONTACTED": 20,
    "QUALIFIED": 30,
    "PROPERTY_SHARED": 40,
    "VIEWING": 50,
    "WON": 70,
    "LOST": 80,
}


def advance_lead_stage(
    tenant: dict[str, Any],
    lead_id: Any,
    target_stage: str,
) -> str | None:
    """Move an active chat lead forward without overriding closed/manual stages."""
    target = str(target_stage or "").strip().upper()
    if target not in _LEAD_STAGE_ORDER or not lead_id:
        return None

    with tenant_conn(tenant) as conn:
        current = conn.execute(
            """
            SELECT l.stage_code, s.is_closed,
                   EXISTS(SELECT 1 FROM pipeline_stages target WHERE target.code=%s) AS target_exists
            FROM leads l
            JOIN pipeline_stages s ON s.code=l.stage_code
            WHERE l.id=%s AND l.status='ACTIVE'
            FOR UPDATE OF l
            """,
            (target, lead_id),
        ).fetchone()
        if not current:
            return None

        old_stage = str(current["stage_code"] or "").upper()
        if (not current["target_exists"] or current["is_closed"]
                or _LEAD_STAGE_ORDER.get(old_stage, 0) >= _LEAD_STAGE_ORDER[target]):
            return old_stage

        row = conn.execute(
            "UPDATE leads SET stage_code=%s,updated_at=NOW() WHERE id=%s RETURNING stage_code",
            (target, lead_id),
        ).fetchone()
        if row:
            conn.execute(
                """INSERT INTO tenant_audit_logs(user_id,action,details)
                   VALUES(NULL,'BRAIN_LEAD_STAGE_ADVANCED',%s::jsonb)""",
                (json.dumps({
                    "lead_id": str(lead_id),
                    "from_stage": old_stage,
                    "to_stage": target,
                    "source": "website_brain",
                }),),
            )
            return str(row["stage_code"])
    return None


def normalize_phone(
    value: Any,
) -> dict[str, str] | None:
    """
    Conservative phone normalization.

    normalized_value is digits-only so Website/WhatsApp can match
    despite spaces, dashes or parentheses.
    """
    raw = str(
        value or ""
    ).strip()

    if not raw:
        return None

    digits = re.sub(
        r"\D",
        "",
        raw,
    )

    if not (
        7
        <= len(digits)
        <= 15
    ):
        return None

    display = (
        f"+{digits}"
        if raw.startswith("+")
        else digits
    )

    return {
        "identity_type": "PHONE",
        "identity_value": display,
        "normalized_value": digits,
    }


def normalize_email(
    value: Any,
) -> dict[str, str] | None:
    raw = str(
        value or ""
    ).strip().lower()

    if not raw:
        return None

    if not re.fullmatch(
        r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}",
        raw,
        flags=re.IGNORECASE,
    ):
        return None

    return {
        "identity_type": "EMAIL",
        "identity_value": raw,
        "normalized_value": raw,
    }


def identities_from_state(
    state: dict[str, Any],
) -> list[dict[str, str]]:
    identities: list[
        dict[str, str]
    ] = []

    phone = normalize_phone(
        state.get(
            "customer_phone"
        )
    )

    if phone:
        identities.append(
            phone
        )

    email = normalize_email(
        state.get(
            "customer_email"
        )
    )

    if email:
        identities.append(
            email
        )

    return identities


def _lead_requirements(
    state: dict[str, Any],
) -> dict[str, Any]:
    result: dict[
        str,
        Any,
    ] = {}

    mapping = {
        "purpose":
            "purpose",

        "area":
            "preferred_area",

        "property_type":
            "property_type",

        "bedrooms":
            "bedrooms",

        "budget_min":
            "budget_min",

        "budget_max":
            "budget_max",
    }

    for state_field, lead_field in mapping.items():
        value = state.get(
            state_field
        )

        if value not in (
            None,
            "",
        ):
            result[
                lead_field
            ] = value

    return result


def basic_requirements_complete(state: dict[str, Any]) -> bool:
    """Keep CRM qualification aligned with the Brain's required search fields."""
    purpose = str(state.get("purpose") or "").strip().upper()
    area = str(state.get("area") or "").strip()
    bedrooms = state.get("bedrooms")
    budget = state.get("budget_max")
    return (
        purpose in {"RENT", "SALE"}
        and bool(area)
        and bedrooms not in (None, "")
        and budget not in (None, "")
    )


def _lead_by_identity_link(
    tenant: dict[str, Any],
    identities: list[dict[str, str]],
) -> dict[str, Any] | None:
    if not identities:
        return None

    with tenant_conn(
        tenant
    ) as conn:
        for identity in identities:
            row = conn.execute(
                """
                SELECT
                    l.*
                FROM customer_identity_links i
                JOIN leads l
                  ON l.id=i.lead_id
                WHERE i.identity_type=%s
                  AND i.normalized_value=%s
                  AND l.status='ACTIVE'
                LIMIT 1
                """,
                (
                    identity[
                        "identity_type"
                    ],
                    identity[
                        "normalized_value"
                    ],
                ),
            ).fetchone()

            if row:
                return dict(
                    row
                )

    return None


def _email_identity_for_lead(tenant: dict[str, Any], lead_id: Any) -> str | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """SELECT normalized_value FROM customer_identity_links
               WHERE lead_id=%s AND identity_type='EMAIL'
               ORDER BY updated_at DESC LIMIT 1""",
            (lead_id,),
        ).fetchone()
    return str(row["normalized_value"]) if row else None


def _lead_by_existing_crm_contact(
    tenant: dict[str, Any],
    identities: list[dict[str, str]],
) -> dict[str, Any] | None:
    """
    Compatibility lookup for leads created before A5.
    """
    with tenant_conn(
        tenant
    ) as conn:
        for identity in identities:
            if (
                identity[
                    "identity_type"
                ]
                == "PHONE"
            ):
                row = conn.execute(
                    """
                    SELECT *
                    FROM leads
                    WHERE status='ACTIVE'
                      AND regexp_replace(
                            COALESCE(phone,''),
                            '[^0-9]',
                            '',
                            'g'
                          )=%s
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (
                        identity[
                            "normalized_value"
                        ],
                    ),
                ).fetchone()

            else:
                row = conn.execute(
                    """
                    SELECT *
                    FROM leads
                    WHERE status='ACTIVE'
                      AND LOWER(
                            COALESCE(email,'')
                          )=%s
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (
                        identity[
                            "normalized_value"
                        ],
                    ),
                ).fetchone()

            if row:
                return dict(
                    row
                )

    return None


def _get_lead(
    tenant: dict[str, Any],
    lead_id: Any,
) -> dict[str, Any] | None:
    if not lead_id:
        return None

    with tenant_conn(
        tenant
    ) as conn:
        row = conn.execute(
            """
            SELECT *
            FROM leads
            WHERE id=%s
              AND status='ACTIVE'
            LIMIT 1
            """,
            (
                lead_id,
            ),
        ).fetchone()

    return (
        dict(row)
        if row
        else None
    )


def _create_lead(
    tenant: dict[str, Any],
    state: dict[str, Any],
    identities: list[dict[str, str]],
) -> dict[str, Any]:
    raw_name = state.get("customer_name")
    name = (raw_name.strip()[:180] if isinstance(raw_name, str) and raw_name.strip() else "Website Visitor")

    phone = next(
        (
            item[
                "identity_value"
            ]
            for item in identities
            if item[
                "identity_type"
            ] == "PHONE"
        ),
        None,
    )

    email = next(
        (
            item[
                "identity_value"
            ]
            for item in identities
            if item[
                "identity_type"
            ] == "EMAIL"
        ),
        None,
    )

    phone_identity = next(
        (item for item in identities if item.get("identity_type") == "PHONE"),
        None,
    )
    phone_digits = phone_identity.get("normalized_value") if phone_identity else None

    requirements = (
        _lead_requirements(
            state
        )
    )

    matched_lead = None
    row = None
    with tenant_conn(tenant) as conn:
        if phone_digits:
            # Share the phone lock used by manual CRM lead writes so concurrent
            # Brain and manual submissions cannot create the same active lead.
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (phone_digits,))
            matched_lead = conn.execute(
                """SELECT * FROM leads
                   WHERE status='ACTIVE'
                     AND regexp_replace(COALESCE(phone,''),'[^0-9]','','g')=%s
                   ORDER BY updated_at DESC
                   LIMIT 1 FOR UPDATE""",
                (phone_digits,),
            ).fetchone()

        if not matched_lead:
            row = conn.execute(
                """
                INSERT INTO leads(
                    full_name,phone,email,lead_source,stage_code,purpose,
                    preferred_area,property_type,bedrooms,budget_min,budget_max,
                    currency,notes,status,created_by,created_at,updated_at
                )
                VALUES(
                    %s,%s,%s,'Website Chat',%s,%s,%s,%s,%s,%s,%s,'AED',
                    'Created from AgentOS inbound Website Chat.','ACTIVE',NULL,NOW(),NOW()
                )
                RETURNING *
                """,
                (
                    name,
                    phone,
                    email,
                    'NEW',
                    requirements.get("purpose"),
                    requirements.get("preferred_area"),
                    requirements.get("property_type"),
                    requirements.get("bedrooms"),
                    requirements.get("budget_min"),
                    requirements.get("budget_max"),
                ),
            ).fetchone()

    if matched_lead:
        matched_lead = dict(matched_lead)
        existing_email = normalize_email(matched_lead.get("email"))
        incoming_email = normalize_email(email)
        existing_email_value = (existing_email or {}).get("normalized_value") or _email_identity_for_lead(
            tenant, matched_lead["id"]
        )
        if (existing_email_value and incoming_email
                and existing_email_value.lower() != incoming_email["normalized_value"].lower()):
            raise ValueError("This phone number is already linked to a different email address. Please check your details.")
        return _update_lead_from_state(tenant, matched_lead, state, identities)

    return dict(
        row
    )


def _update_lead_from_state(
    tenant: dict[str, Any],
    lead: dict[str, Any],
    state: dict[str, Any],
    identities: list[dict[str, str]],
) -> dict[str, Any]:
    values = (
        _lead_requirements(
            state
        )
    )

    raw_name = state.get("customer_name")
    name = raw_name.strip() if isinstance(raw_name, str) else ""

    if name:
        values[
            "full_name"
        ] = name[
            :180
        ]

    phone = next(
        (
            item[
                "identity_value"
            ]
            for item in identities
            if item[
                "identity_type"
            ] == "PHONE"
        ),
        None,
    )

    email = next(
        (
            item[
                "identity_value"
            ]
            for item in identities
            if item[
                "identity_type"
            ] == "EMAIL"
        ),
        None,
    )

    if phone:
        values[
            "phone"
        ] = phone

    if email:
        values[
            "email"
        ] = email

    if not values:
        return lead

    columns = list(
        values.keys()
    )

    assignments = [
        f"{column}=%s"
        for column in columns
    ]

    params = [
        values[
            column
        ]
        for column in columns
    ]

    params.append(
        lead[
            "id"
        ]
    )

    with tenant_conn(
        tenant
    ) as conn:
        phone_identity = next(
            (item for item in identities if item.get("identity_type") == "PHONE"),
            None,
        )
        phone_digits = phone_identity.get("normalized_value") if phone_identity else None
        if phone_digits:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (phone_digits,))
            duplicate = conn.execute(
                """SELECT id FROM leads
                   WHERE status='ACTIVE'
                     AND regexp_replace(COALESCE(phone,''),'[^0-9]','','g')=%s
                     AND id<>%s
                   LIMIT 1""",
                (phone_digits, lead["id"]),
            ).fetchone()
            if duplicate:
                raise ValueError("This phone number is already used by another active lead.")

        row = conn.execute(
            f"""
            UPDATE leads
            SET
                {", ".join(assignments)},
                updated_at=NOW()
            WHERE id=%s
            RETURNING *
            """,
            tuple(
                params
            ),
        ).fetchone()

    return dict(
        row
    )


def _save_identity_links(
    tenant: dict[str, Any],
    lead_id: Any,
    session_id: Any,
    identities: list[dict[str, str]],
):
    with tenant_conn(
        tenant
    ) as conn:
        for identity in identities:
            conn.execute(
                """
                INSERT INTO customer_identity_links(
                    lead_id,
                    identity_type,
                    identity_value,
                    normalized_value,
                    source_channel,
                    first_seen_session_id,
                    last_seen_session_id,
                    created_at,
                    updated_at
                )
                VALUES(
                    %s,%s,%s,%s,
                    'WEBSITE',
                    %s,%s,
                    NOW(),NOW()
                )
                ON CONFLICT(
                    identity_type,
                    normalized_value
                )
                DO UPDATE SET
                    identity_value=
                        EXCLUDED.identity_value,
                    last_seen_session_id=
                        EXCLUDED.last_seen_session_id,
                    updated_at=NOW()
                """,
                (
                    lead_id,
                    identity[
                        "identity_type"
                    ],
                    identity[
                        "identity_value"
                    ],
                    identity[
                        "normalized_value"
                    ],
                    session_id,
                    session_id,
                ),
            )


def _identity_json(
    existing: Any,
    identities: list[dict[str, str]],
) -> dict[str, Any]:
    identity = dict(
        existing
        if isinstance(
            existing,
            dict,
        )
        else {}
    )

    for item in identities:
        if (
            item[
                "identity_type"
            ]
            == "PHONE"
        ):
            identity[
                "phone"
            ] = item[
                "identity_value"
            ]

            identity[
                "phone_normalized"
            ] = item[
                "normalized_value"
            ]

        elif (
            item[
                "identity_type"
            ]
            == "EMAIL"
        ):
            identity[
                "email"
            ] = item[
                "identity_value"
            ]

            identity[
                "email_normalized"
            ] = item[
                "normalized_value"
            ]

    return identity



def _has_business_requirements(
    state: dict[str, Any],
) -> bool:
    if str(
        state.get(
            "intent"
        )
        or ""
    ).strip().lower() == "property_search":
        return True

    return any(
        state.get(
            field
        )
        not in (
            None,
            "",
        )
        for field in (
            "purpose",
            "area",
            "community",
            "building",
            "property_type",
            "bedrooms",
            "budget_min",
            "budget_max",
        )
    )


def sync_conversation_lead(
    *,
    tenant: dict[str, Any],
    session: dict[str, Any],
    state: dict[str, Any],
) -> dict[str, Any] | None:
    """
    Client requirement:
    once the Website visitor starts answering business/qualification questions,
    the conversation becomes a CRM lead.

    Contact details are NOT required at this stage.
    The same anonymous lead is progressively updated and later enriched/linked
    when phone/email is voluntarily provided.
    """
    if not _has_business_requirements(
        state
    ):
        return None

    identities = identities_from_state(
        state
    )

    lead = _get_lead(
        tenant,
        session.get(
            "linked_lead_id"
        ),
    )

    created = False
    matched_by = None

    if lead:
        matched_by = "SESSION_LINK"

    if (
        not lead
        and identities
    ):
        lead = _lead_by_identity_link(
            tenant,
            identities,
        )

        if lead:
            matched_by = "IDENTITY_LINK"

    if (
        not lead
        and identities
    ):
        lead = _lead_by_existing_crm_contact(
            tenant,
            identities,
        )

        if lead:
            matched_by = "EXISTING_CRM_CONTACT"

    if not lead:
        lead = _create_lead(
            tenant,
            state,
            identities,
        )

        created = True
        matched_by = "NEW_CONVERSATION_LEAD"

    else:
        lead = _update_lead_from_state(
            tenant,
            lead,
            state,
            identities,
        )

    lead = _get_lead(tenant, lead["id"]) or lead

    if identities:
        _save_identity_links(
            tenant,
            lead[
                "id"
            ],
            session[
                "id"
            ],
            identities,
        )

    identity = _identity_json(
        session.get(
            "identity_json"
        ),
        identities,
    )

    capture_status = (
        CONTACT_LINKED
        if identities
        else session.get(
            "contact_capture_status"
        )
        or CONTACT_NOT_REQUESTED
    )

    with tenant_conn(
        tenant
    ) as conn:
        conn.execute(
            """
            UPDATE brain_sessions
            SET
                linked_lead_id=%s,
                contact_capture_status=%s,
                identity_json=%s::jsonb,
                updated_at=NOW()
            WHERE id=%s
            """,
            (
                lead[
                    "id"
                ],
                capture_status,
                json.dumps(
                    identity
                ),
                session[
                    "id"
                ],
            ),
        )

    return {
        "lead_id":
            str(
                lead[
                    "id"
                ]
            ),

        "lead_created":
            created,

        "matched_by":
            matched_by,

        "contact_capture_status":
            capture_status,

        "stage_code":
            lead.get("stage_code"),

        "identity":
            identity,

        "version":
            "website-conversation-lead-v1",
    }



def process_contact_identity(
    *,
    tenant: dict[str, Any],
    session: dict[str, Any],
    state: dict[str, Any],
) -> dict[str, Any] | None:
    """
    Create/link CRM lead only when:
    - customer has meaningful property-search intent; and
    - a reliable phone/email has been voluntarily captured.

    This runs before another inventory search so providing a phone
    does not cause the same property result to be repeated.
    """
    if (
        state.get(
            "intent"
        )
        != "property_search"
    ):
        return None

    identities = (
        identities_from_state(
            state
        )
    )

    if not identities:
        return None

    lead = _get_lead(
        tenant,
        session.get(
            "linked_lead_id"
        ),
    )

    created = False
    matched_by = None

    if lead:
        matched_by = (
            "SESSION_LINK"
        )

    if not lead:
        lead = (
            _lead_by_identity_link(
                tenant,
                identities,
            )
        )

        if lead:
            matched_by = (
                "IDENTITY_LINK"
            )

    if not lead:
        lead = (
            _lead_by_existing_crm_contact(
                tenant,
                identities,
            )
        )

        if lead:
            matched_by = (
                "EXISTING_CRM_CONTACT"
            )

    if not lead:
        lead = _create_lead(
            tenant,
            state,
            identities,
        )

        created = True
        matched_by = (
            "NEW_LEAD"
        )

    else:
        lead = (
            _update_lead_from_state(
                tenant,
                lead,
                state,
                identities,
            )
        )

    _save_identity_links(
        tenant,
        lead[
            "id"
        ],
        session[
            "id"
        ],
        identities,
    )

    identity = _identity_json(
        session.get(
            "identity_json"
        ),
        identities,
    )

    with tenant_conn(
        tenant
    ) as conn:
        conn.execute(
            """
            UPDATE brain_sessions
            SET
                linked_lead_id=%s,
                contact_capture_status=%s,
                identity_json=%s::jsonb,
                updated_at=NOW()
            WHERE id=%s
            """,
            (
                lead[
                    "id"
                ],
                CONTACT_LINKED,
                json.dumps(
                    identity
                ),
                session[
                    "id"
                ],
            ),
        )

    action = (
        "CREATE_LEAD"
        if created
        else "LINK_LEAD"
    )

    reply = (
        "Thanks — I've saved your contact details with your "
        "property requirements, so we can continue from here "
        "without starting over."
    )

    return {
        "handled_turn": True,
        "executed_action":
            "CREATE_OR_LINK_LEAD",

        "lead_action":
            action,

        "lead_id":
            str(
                lead[
                    "id"
                ]
            ),

        "lead_created":
            created,

        "matched_by":
            matched_by,

        "contact_capture_status":
            CONTACT_LINKED,

        "identity":
            identity,

        "identities": identities,

        "reply": reply,

        "version":
            CONTACT_VERSION,
    }


def should_request_contact(
    *,
    session: dict[str, Any],
    state: dict[str, Any],
    tool_result: dict[str, Any] | None,
) -> bool:
    if not tool_result:
        return False

    if int(
        tool_result.get(
            "total_count"
        )
        or 0
    ) <= 0:
        return False

    if identities_from_state(
        state
    ):
        return False

    if session.get(
        "linked_lead_id"
    ):
        return False

    status = str(
        session.get(
            "contact_capture_status"
        )
        or CONTACT_NOT_REQUESTED
    ).upper()

    return (
        status
        == CONTACT_NOT_REQUESTED
    )


def mark_contact_requested(
    *,
    tenant: dict[str, Any],
    session_id: Any,
):
    with tenant_conn(
        tenant
    ) as conn:
        conn.execute(
            """
            UPDATE brain_sessions
            SET
                contact_capture_status=%s,
                updated_at=NOW()
            WHERE id=%s
            """,
            (
                CONTACT_REQUESTED,
                session_id,
            ),
        )


def contact_request_sentence() -> str:
    return (
        "If you'd like, I can help you continue with these options. "
        "What's the best phone number to reach you on?"
    )


def sync_linked_lead_requirements(
    *,
    tenant: dict[str, Any],
    linked_lead_id: Any,
    state: dict[str, Any],
    state_updates: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """
    Silently keep an already-linked CRM lead synchronized when the
    customer changes business requirements later.

    This is intentionally NOT a customer-facing CREATE/LINK action.
    """
    if not linked_lead_id:
        return None

    updates = (
        state_updates
        if isinstance(
            state_updates,
            dict,
        )
        else {}
    )

    business_keys = {
        "purpose",
        "area",
        "property_type",
        "bedrooms",
        "budget_min",
        "budget_max",
        "customer_name",
        "customer_phone",
        "customer_email",
    }

    if not any(
        key in business_keys
        for key in updates
    ):
        return None

    lead = _get_lead(
        tenant,
        linked_lead_id,
    )

    if not lead:
        return None

    identities = identities_from_state(
        state
    )

    updated = _update_lead_from_state(
        tenant,
        lead,
        state,
        identities,
    )

    if identities:
        _save_identity_links(
            tenant,
            updated["id"],
            None,
            identities,
        )

    return {
        "lead_id": str(
            updated["id"]
        ),
        "synced": True,
        "version": CONTACT_VERSION,
    }
