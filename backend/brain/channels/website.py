from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.brain import agent_runtime
from backend.brain.channels import website_contact

from backend.tenant import service as tenant_service
from backend.tenant.service import tenant_conn


CHANNEL = "WEBSITE"
DIRECTION = "INBOUND"
SESSION_STATUS = "ACTIVE"

MAX_MESSAGE_LENGTH = 5000

logger = logging.getLogger(__name__)
SESSION_LIFETIME_DAYS = 30


class WebsiteSessionError(ValueError):
    pass


def resolve_tenant(slug: str) -> dict[str, Any]:
    """
    Resolve tenant before Brain/session work.

    This is the tenant-isolation boundary for public Website Chat.
    The AI never decides which tenant owns the conversation.
    """
    tenant = tenant_service.get_tenant_by_slug(slug)

    try:
        return tenant_service.ensure_workspace_ready(tenant)
    except ValueError as exc:
        raise WebsiteSessionError(str(exc)) from exc


def _token_hash(token: str) -> str:
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def _new_public_token() -> str:
    # Returned to browser once; only SHA-256 hash is persisted.
    return secrets.token_urlsafe(32)


def _normalize_visitor_id(value: Any) -> str:
    if value:
        try:
            return str(uuid.UUID(str(value)))
        except Exception as exc:
            raise WebsiteSessionError(
                "visitor_id must be a valid UUID."
            ) from exc

    return str(uuid.uuid4())


def _session_row(
    tenant: dict[str, Any],
    session_id: str,
) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT
                id,
                visitor_id,
                channel,
                direction,
                public_token_hash,
                status,
                identity_json,
                state_json,
                linked_lead_id,
                contact_capture_status,
                outcome_status,
                handoff_requested_at,
                ended_at,
                last_message_at,
                expires_at,
                created_at,
                updated_at
            FROM brain_sessions
            WHERE id=%s
              AND channel=%s
              AND direction=%s
            LIMIT 1
            """,
            (
                session_id,
                CHANNEL,
                DIRECTION,
            ),
        ).fetchone()

    return dict(row) if row else None


def _assert_session_access(
    tenant: dict[str, Any],
    session_id: str,
    public_token: str,
) -> dict[str, Any]:
    if not public_token:
        raise WebsiteSessionError(
            "Website session token is required."
        )

    session = _session_row(
        tenant,
        session_id,
    )

    if not session:
        raise WebsiteSessionError(
            "Website conversation session was not found."
        )

    expected_hash = str(
        session.get("public_token_hash")
        or ""
    )

    actual_hash = _token_hash(
        public_token
    )

    if (
        not expected_hash
        or not hmac.compare_digest(
            expected_hash,
            actual_hash,
        )
    ):
        raise WebsiteSessionError(
            "Website session token is invalid."
        )

    if session.get("status") != "ACTIVE":
        raise WebsiteSessionError(
            "Website conversation session is not active."
        )

    expires_at = session.get("expires_at")

    if (
        expires_at
        and expires_at
        < datetime.now(timezone.utc)
    ):
        raise WebsiteSessionError(
            "Website conversation session has expired."
        )

    # Server-side protection: legacy anonymous sessions are not allowed to chat.
    identity = session.get("identity_json") or {}
    if not (session.get("linked_lead_id") and identity.get("entry_verified") is True):
        raise WebsiteSessionError("Complete the required customer details before chatting.")

    return session


def create_session(
    tenant: dict[str, Any],
    *,
    visitor_id: str | None = None,
    initial_identity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Create one anonymous inbound Website session.

    No tenant user login is required.
    Phase 2H-A5 supports Website contact capture and CRM lead identity linking.
    """
    identity = initial_identity if isinstance(initial_identity, dict) else {}
    name = identity.get("full_name")
    name = name.strip() if isinstance(name, str) else ""
    phone = website_contact.normalize_phone(identity.get("phone"))
    email = website_contact.normalize_email(identity.get("email"))
    if not (2 <= len(name) <= 180 and phone and email):
        raise WebsiteSessionError("Name, valid phone number, and email are required before chatting.")
    if any(ch.isdigit() for ch in name) or any(ch in "<>\n\r" for ch in name):
        raise WebsiteSessionError("Enter a valid customer name.")

    # A phone number identifies the existing CRM lead. Reusing that phone
    # with a different email is an identity conflict and must be corrected.
    phone_lead = website_contact._lead_by_identity_link(tenant, [phone])
    if not phone_lead:
        phone_lead = website_contact._lead_by_existing_crm_contact(tenant, [phone])
    if phone_lead:
        existing_email = website_contact.normalize_email(phone_lead.get("email"))
        existing_email_value = (existing_email or {}).get("normalized_value") or website_contact._email_identity_for_lead(
            tenant, phone_lead["id"]
        )
        if (existing_email_value
                and existing_email_value.lower() != email["normalized_value"].lower()):
            raise WebsiteSessionError(
                "This phone number is already linked to a different email address. Please check your details."
            )

    normalized_visitor_id = _normalize_visitor_id(
        visitor_id
    )

    public_token = _new_public_token()
    public_token_hash = _token_hash(
        public_token
    )

    expires_at = (
        datetime.now(timezone.utc)
        + timedelta(
            days=SESSION_LIFETIME_DAYS
        )
    )

    identity_json = {
        "full_name": name,
        "phone": phone["identity_value"],
        "email": email["identity_value"],
        "entry_verified": True,
    }

    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            INSERT INTO brain_sessions(
                created_by,
                customer_name,
                channel,
                direction,
                visitor_id,
                public_token_hash,
                status,
                identity_json,
                state_json,
                linked_lead_id,
                contact_capture_status,
                outcome_status,
                handoff_requested_at,
                ended_at,
                last_message_at,
                expires_at,
                created_at,
                updated_at
            )
            VALUES(
                NULL,
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                %s::jsonb,
                %s::jsonb,
                NULL,
                'NOT_REQUESTED',
                'CONTINUE',
                NULL,
                NULL,
                NULL,
                %s,
                NOW(),
                NOW()
            )
            RETURNING
                id,
                visitor_id,
                channel,
                direction,
                status,
                identity_json,
                state_json,
                linked_lead_id,
                contact_capture_status,
                outcome_status,
                handoff_requested_at,
                ended_at,
                last_message_at,
                expires_at,
                created_at,
                updated_at
            """,
            (
                name,
                CHANNEL,
                DIRECTION,
                normalized_visitor_id,
                public_token_hash,
                SESSION_STATUS,
                json.dumps(identity_json, default=str),
                json.dumps({"customer_name": name, "customer_phone": phone["identity_value"], "customer_email": email["identity_value"]}),
                expires_at,
            ),
        ).fetchone()

    result = dict(row)

    # Capture CRM contact before issuing a usable session token.
    try:
        existing = phone_lead or website_contact._lead_by_existing_crm_contact(tenant, [email])
        if existing:
            lead = website_contact._update_lead_from_state(
                tenant, existing,
                {"customer_name": name, "customer_phone": phone["identity_value"], "customer_email": email["identity_value"]},
                [phone, email],
            )
        else:
            lead = website_contact._create_lead(
                tenant,
                {"customer_name": name},
                [phone, email],
            )
        website_contact._save_identity_links(tenant, lead["id"], row["id"], [phone, email])
        with tenant_conn(tenant) as conn:
            conn.execute("""
                UPDATE brain_sessions
                SET linked_lead_id=%s, contact_capture_status='LINKED',
                    state_json=%s::jsonb, updated_at=NOW()
                WHERE id=%s
            """, (lead["id"], json.dumps({
                "customer_name": name, "customer_phone": phone["identity_value"],
                "customer_email": email["identity_value"]
            }), row["id"]))
        result["linked_lead_id"] = str(lead["id"])
        result["contact_capture_status"] = "LINKED"
        result["state_json"] = {"customer_name": name, "customer_phone": phone["identity_value"], "customer_email": email["identity_value"]}
    except Exception as exc:
        logger.exception("Website entry CRM capture failed")
        with tenant_conn(tenant) as conn:
            conn.execute("DELETE FROM brain_sessions WHERE id=%s", (row["id"],))
        if isinstance(exc, ValueError) and any(
            message in str(exc)
            for message in ("different email address", "already used by another active lead")
        ):
            raise WebsiteSessionError(str(exc)) from exc
        raise WebsiteSessionError("Could not save customer information. Please retry.")

    # Plain token is returned only to the browser/client.
    result["session_token"] = public_token
    result["phase"] = "2H-A11"

    return result


def _recent_conversation(
    tenant: dict[str, Any],
    session_id: str,
    limit: int = 10,
) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            """
            SELECT
                role,
                content,
                metadata,
                created_at
            FROM brain_messages
            WHERE session_id=%s
              AND role IN ('CUSTOMER','ASSISTANT')
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (
                session_id,
                max(
                    1,
                    min(
                        int(limit),
                        30,
                    ),
                ),
            ),
        ).fetchall()

    return [
        dict(row)
        for row
        in reversed(rows)
    ]


def add_customer_message(
    tenant: dict[str, Any],
    *,
    session_id: str,
    public_token: str,
    message: str,
) -> dict[str, Any]:
    """
    Phase 2H-A11 Brain-first Website runtime.

    Conversation decisions are made by the central LLM Brain.

    Deterministic code is restricted to:
    - tenant/session isolation
    - schema validation
    - real tool execution
    - DB/CRM/media/weather access
    - persistence/audit
    """
    session = _assert_session_access(
        tenant,
        session_id,
        public_token,
    )

    clean_message = str(
        message or ""
    ).strip()

    if not clean_message:
        raise WebsiteSessionError(
            "Message is required."
        )

    if len(
        clean_message
    ) > MAX_MESSAGE_LENGTH:
        raise WebsiteSessionError(
            (
                "Message is too long. "
                f"Maximum length is {MAX_MESSAGE_LENGTH} characters."
            )
        )

    previous_history = _recent_conversation(
        tenant,
        str(
            session[
                "id"
            ]
        ),
        limit=14,
    )

    initial_metadata = {
        "channel":
            CHANNEL,

        "direction":
            DIRECTION,

        "phase":
            "2H-A11",

        "processing":
            "brain_planning",
    }

    # Persist customer turn first.
    with tenant_conn(
        tenant
    ) as conn:
        message_row = conn.execute(
            """
            INSERT INTO brain_messages(
                session_id,
                role,
                content,
                metadata,
                created_at
            )
            VALUES(
                %s,
                'CUSTOMER',
                %s,
                %s::jsonb,
                NOW()
            )
            RETURNING
                id,
                session_id,
                role,
                content,
                metadata,
                created_at
            """,
            (
                session[
                    "id"
                ],
                clean_message,
                json.dumps(initial_metadata, default=str),
            ),
        ).fetchone()

        conn.execute(
            """
            UPDATE brain_sessions
            SET
                last_message_at=NOW(),
                updated_at=NOW()
            WHERE id=%s
            """,
            (
                session[
                    "id"
                ],
            ),
        )

    current_state = dict(
        session.get(
            "state_json"
        )
        or {}
    )

    runtime_result = None
    runtime_trace_id = None
    assistant_message = None
    runtime_error = None

    try:
        runtime_result = (
            agent_runtime.run_turn(
                tenant=tenant,
                session=session,
                current_state=
                    current_state,
                history=
                    previous_history,
                customer_message=
                    clean_message,
            )
        )
        runtime_trace_id = runtime_result.get("trace_id")

        # Contact submission creates a NEW lead. The first successful Brain
        # reply is the first customer interaction and moves it to CONTACTED.
        linked_lead_id = runtime_result.get("linked_lead_id")
        if linked_lead_id and runtime_result.get("brain_reply"):
            try:
                stage = website_contact.advance_lead_stage(
                    tenant, linked_lead_id, "CONTACTED")
                lead_sync = runtime_result.get("lead_sync")
                if isinstance(lead_sync, dict) and stage:
                    lead_sync["stage_code"] = stage
                if website_contact.basic_requirements_complete(
                    runtime_result.get("state") or {}
                ):
                    stage = website_contact.advance_lead_stage(
                        tenant, linked_lead_id, "QUALIFIED")
                    if isinstance(lead_sync, dict) and stage:
                        lead_sync["stage_code"] = stage
            except Exception:
                logger.exception("Website Brain stage update failed")

        updated_state = dict(
            runtime_result[
                "state"
            ]
        )

        action_name = (
            runtime_result[
                "action_name"
            ]
        )

        outcome = (
            runtime_result[
                "conversation_outcome"
            ]
        )

        customer_metadata = {
            "channel":
                CHANNEL,

            "direction":
                DIRECTION,

            "phase":
                "2H-A11",

            "processing":
                "brain_complete",

            "brain": {
                "runtime_version":
                    runtime_result[
                        "runtime_version"
                    ],

                "scope":
                    runtime_result[
                        "scope"
                    ],

                "intent":
                    runtime_result[
                        "intent"
                    ],

                "response_language":
                    runtime_result[
                        "response_language"
                    ],

                "state_updates":
                    runtime_result[
                        "state_updates"
                    ],

                "clear_fields":
                    runtime_result[
                        "clear_fields"
                    ],

                "action":
                    action_name,

                "action_arguments":
                    runtime_result[
                        "action_arguments"
                    ],

                "reason":
                    runtime_result[
                        "plan_reason"
                    ],

                "provider":
                    runtime_result[
                        "provider"
                    ],

                "model":
                    runtime_result[
                        "model"
                    ],
            },

            "tool": (
                runtime_result[
                    "tool_result"
                ].get(
                    "tool"
                )
                if isinstance(
                    runtime_result.get(
                        "tool_result"
                    ),
                    dict,
                )
                else None
            ),

            "conversation_outcome":
                outcome,

            "contact_capture":
                runtime_result.get(
                    "contact_capture"
                ),
        }

        assistant_metadata = {
            "channel":
                CHANNEL,

            "direction":
                DIRECTION,

            "phase":
                "2H-A11",

            "source":
                "brain_first_runtime",

            "scope":
                runtime_result[
                    "scope"
                ],

            "intent":
                runtime_result[
                    "intent"
                ],

            "response_language":
                runtime_result[
                    "response_language"
                ],

            "next_action":
                action_name,

            "executed_action":
                runtime_result.get(
                    "executed_action"
                ),

            "provider":
                runtime_result[
                    "provider"
                ],

            "model":
                runtime_result[
                    "model"
                ],

            "runtime_version":
                runtime_result[
                    "runtime_version"
                ],

            "tool_result":
                runtime_result.get(
                    "tool_result"
                ),

            "ui_payload":
                runtime_result.get(
                    "ui_payload"
                ),

            "lead_id":
                runtime_result.get(
                    "linked_lead_id"
                ),

            "lead_sync":
                runtime_result.get(
                    "lead_sync"
                ),

            "contact_capture_status": (
                runtime_result[
                    "contact_capture"
                ].get(
                    "status"
                )
                if runtime_result.get(
                    "contact_capture"
                )
                else None
            ),
        }

        with tenant_conn(
            tenant
        ) as conn:
            conn.execute(
                """
                UPDATE brain_messages
                SET metadata=%s::jsonb
                WHERE id=%s
                """,
                (
                    json.dumps(customer_metadata, default=str),
                    message_row[
                        "id"
                    ],
                ),
            )

            conn.execute(
                """
                UPDATE brain_sessions
                SET
                    state_json=%s::jsonb,
                    linked_lead_id=
                        COALESCE(%s, linked_lead_id),
                    outcome_status=%s,
                    handoff_requested_at=
                        CASE
                            WHEN %s='HANDOFF_REQUESTED'
                            THEN COALESCE(handoff_requested_at, NOW())
                            ELSE handoff_requested_at
                        END,
                    ended_at=
                        CASE
                            WHEN %s='ENDED'
                            THEN COALESCE(ended_at, NOW())
                            ELSE ended_at
                        END,
                    updated_at=NOW()
                WHERE id=%s
                """,
                (
                    json.dumps(updated_state, default=str),
                    runtime_result.get(
                        "linked_lead_id"
                    ),
                    outcome,
                    outcome,
                    outcome,
                    session[
                        "id"
                    ],
                ),
            )

            assistant_message = conn.execute(
                """
                INSERT INTO brain_messages(
                    session_id,
                    role,
                    content,
                    metadata,
                    created_at
                )
                VALUES(
                    %s,
                    'ASSISTANT',
                    %s,
                    %s::jsonb,
                    NOW()
                )
                RETURNING
                    id,
                    session_id,
                    role,
                    content,
                    metadata,
                    created_at
                """,
                (
                    session[
                        "id"
                    ],
                    runtime_result[
                        "brain_reply"
                    ],
                    json.dumps(assistant_metadata, default=str),
                ),
            ).fetchone()

        processing_status = (
            "STORED_BRAIN_FIRST_COMPLETE"
        )

    except agent_runtime.BrainRuntimeError as exc:
        runtime_trace_id = getattr(exc, "trace_id", None)
        updated_state = (
            current_state
        )

        runtime_error = str(
            exc
        )

        processing_status = "MODEL_RESPONSE_UNAVAILABLE"

        failure_metadata = {
            "channel":
                CHANNEL,

            "direction":
                DIRECTION,

            "phase":
                "2H-A11",

            "processing":
                "brain_runtime_fallback",

            "brain_error":
                runtime_error,
        }

        with tenant_conn(
            tenant
        ) as conn:
            conn.execute(
                """
                UPDATE brain_messages
                SET metadata=%s::jsonb
                WHERE id=%s
                """,
                (
                    json.dumps(
                        failure_metadata,
                        default=str,
                    ),
                    message_row[
                        "id"
                    ],
                ),
            )

        assistant_message = None

        # Preserve the failure code for the operator; never silently turn a
        # failed request into a "successful" empty response.
        logger.warning("Website Brain runtime fallback: %s", runtime_error)

    except Exception as exc:
        logger.exception(
            "Unexpected Website Brain failure"
        )

        updated_state = (
            current_state
        )

        internal_error = (
            "unexpected_runtime_error:"
            + exc.__class__.__name__
            + ":"
            + str(
                exc
            )
        )

        processing_status = "MODEL_RESPONSE_UNAVAILABLE"

        with tenant_conn(
            tenant
        ) as conn:
            conn.execute(
                """
                UPDATE brain_messages
                SET metadata=%s::jsonb
                WHERE id=%s
                """,
                (
                    json.dumps(
                        {
                            "channel":
                                CHANNEL,
                            "direction":
                                DIRECTION,
                            "phase":
                                "2H-A11",
                            "processing":
                                "unexpected_runtime_fallback",
                            "brain_error":
                                internal_error,
                        },
                        default=str,
                    ),
                    message_row[
                        "id"
                    ],
                ),
            )

        assistant_message = None

        # Error details remain in server logs; expose a safe error category only.
        runtime_error = "unexpected_runtime_error:" + exc.__class__.__name__


    with tenant_conn(
        tenant
    ) as conn:
        count_row = conn.execute(
            """
            SELECT COUNT(*)::int AS count
            FROM brain_messages
            WHERE session_id=%s
            """,
            (
                session[
                    "id"
                ],
            ),
        ).fetchone()

        refreshed_message = conn.execute(
            """
            SELECT
                id,
                session_id,
                role,
                content,
                metadata,
                created_at
            FROM brain_messages
            WHERE id=%s
            """,
            (
                message_row[
                    "id"
                ],
            ),
        ).fetchone()

    return {
        "accepted":
            True,

        "phase":
            "2H-A11",

        "processing_status":
            processing_status,

        "trace_id": (
            runtime_trace_id
        ),

        "message":
            dict(
                refreshed_message
            ),

        "assistant_message": (
            dict(
                assistant_message
            )
            if assistant_message
            else None
        ),

        "session_id":
            str(
                session[
                    "id"
                ]
            ),

        "visitor_id":
            str(
                session[
                    "visitor_id"
                ]
            ),

        "state":
            updated_state,

        "state_updates": (
            runtime_result[
                "state_updates"
            ]
            if runtime_result
            else {}
        ),

        "clear_fields": (
            runtime_result[
                "clear_fields"
            ]
            if runtime_result
            else []
        ),

        "scope": (
            runtime_result[
                "scope"
            ]
            if runtime_result
            else None
        ),

        "intent": (
            runtime_result[
                "intent"
            ]
            if runtime_result
            else None
        ),

        "response_language": (
            runtime_result[
                "response_language"
            ]
            if runtime_result
            else None
        ),

        "conversation_outcome": (
            runtime_result[
                "conversation_outcome"
            ]
            if runtime_result
            else "CONTINUE"
        ),

        "decision": (
            {
                "next_action":
                    runtime_result[
                        "action_name"
                    ],

                "reason":
                    runtime_result[
                        "plan_reason"
                    ],

                "version":
                    runtime_result[
                        "runtime_version"
                    ],
            }
            if runtime_result
            else None
        ),

        "next_action": (
            runtime_result[
                "action_name"
            ]
            if runtime_result
            else None
        ),

        "executed_action": (
            runtime_result.get(
                "executed_action"
            )
            if runtime_result
            else None
        ),

        "tool_result": (
            runtime_result.get(
                "tool_result"
            )
            if runtime_result
            else None
        ),

        "ui_payload": (
            runtime_result.get(
                "ui_payload"
            )
            if runtime_result
            else None
        ),

        "contact_capture": (
            runtime_result.get(
                "contact_capture"
            )
            if runtime_result
            else None
        ),

        "linked_lead_id": (
            runtime_result.get(
                "linked_lead_id"
            )
            if runtime_result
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
        ),

        "brain_error":
            runtime_error,

        "message_count":
            int(
                count_row[
                    "count"
                ]
                or 0
            ),

        "brain_reply": (
            runtime_result["brain_reply"]
            if runtime_result and runtime_result.get("brain_reply")
            else (assistant_message.get("content") if assistant_message else None)
        ),
    }


def get_session(
    tenant: dict[str, Any],
    *,
    session_id: str,
    public_token: str,
    message_limit: int = 50,
) -> dict[str, Any]:
    session = _assert_session_access(
        tenant,
        session_id,
        public_token,
    )

    safe_limit = max(
        1,
        min(
            int(
                message_limit
                or 50
            ),
            100,
        ),
    )

    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                role,
                content,
                metadata,
                created_at
            FROM brain_messages
            WHERE session_id=%s
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (
                session["id"],
                safe_limit,
            ),
        ).fetchall()

    messages = [
        dict(
            row
        )
        for row
        in reversed(
            rows
        )
    ]

    # Never return public_token_hash.
    return {
        "id": str(
            session["id"]
        ),
        "visitor_id": str(
            session["visitor_id"]
        ),
        "channel": session["channel"],
        "direction": session["direction"],
        "status": session["status"],
        "identity": dict(
            session.get(
                "identity_json"
            )
            or {}
        ),

        "linked_lead_id": (
            str(
                session[
                    "linked_lead_id"
                ]
            )
            if session.get(
                "linked_lead_id"
            )
            else None
        ),

        "contact_capture_status":
            session.get(
                "contact_capture_status"
            ),

        "outcome_status":
            session.get(
                "outcome_status"
            ),

        "handoff_requested_at":
            session.get(
                "handoff_requested_at"
            ),

        "ended_at":
            session.get(
                "ended_at"
            ),

        "state": dict(
            session.get(
                "state_json"
            )
            or {}
        ),
        "last_message_at":
            session.get(
                "last_message_at"
            ),
        "expires_at":
            session.get(
                "expires_at"
            ),
        "created_at":
            session.get(
                "created_at"
            ),
        "updated_at":
            session.get(
                "updated_at"
            ),
        "messages": messages,
        "phase": "2H-A11",
    }


def export_session(
    tenant: dict[str, Any],
    *,
    session_id: str,
    public_token: str,
) -> dict[str, Any]:
    """
    Export the current Website Brain test conversation.

    Token/tenant isolation is identical to the normal Website session endpoint.
    """
    session = _assert_session_access(
        tenant,
        session_id,
        public_token,
    )

    with tenant_conn(
        tenant
    ) as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                role,
                content,
                metadata,
                created_at
            FROM brain_messages
            WHERE session_id=%s
              AND role IN ('CUSTOMER','ASSISTANT')
            ORDER BY created_at ASC
            LIMIT 2000
            """,
            (
                session[
                    "id"
                ],
            ),
        ).fetchall()

    messages = [
        dict(
            row
        )
        for row
        in rows
    ]

    return {
        "session_id":
            str(
                session[
                    "id"
                ]
            ),

        "visitor_id":
            str(
                session[
                    "visitor_id"
                ]
            ),

        "channel":
            session.get(
                "channel"
            ),

        "status":
            session.get(
                "status"
            ),

        "outcome_status":
            session.get(
                "outcome_status"
            ),

        "linked_lead_id": (
            str(
                session[
                    "linked_lead_id"
                ]
            )
            if session.get(
                "linked_lead_id"
            )
            else None
        ),

        "state":
            dict(
                session.get(
                    "state_json"
                )
                or {}
            ),

        "created_at":
            session.get(
                "created_at"
            ),

        "last_message_at":
            session.get(
                "last_message_at"
            ),

        "messages":
            messages,
    }


def export_session_text(
    data: dict[str, Any],
    business_name: str,
) -> str:
    lines = [
        "AgentOS Website Brain Test Conversation",
        f"Business: {business_name}",
        f"Session: {data.get('session_id')}",
        f"Status: {data.get('status')}",
        f"Outcome: {data.get('outcome_status')}",
        "",
        "Conversation",
        "------------",
    ]

    for item in (
        data.get(
            "messages"
        )
        or []
    ):
        role = str(
            item.get(
                "role"
            )
            or ""
        ).upper()

        label = (
            "Customer"
            if role == "CUSTOMER"
            else "Brain"
        )

        created = item.get(
            "created_at"
        )

        stamp = (
            created.isoformat()
            if hasattr(
                created,
                "isoformat",
            )
            else str(
                created
                or ""
            )
        )

        lines.append(
            f"[{stamp}] {label}:"
        )

        lines.append(
            str(
                item.get(
                    "content"
                )
                or ""
            )
        )

        lines.append(
            ""
        )

    lines.extend([
        "Final State",
        "-----------",
        json.dumps(
            data.get(
                "state"
            )
            or {},
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        "",
    ])

    return "\n".join(
        lines
    )
