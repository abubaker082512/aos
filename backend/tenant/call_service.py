from __future__ import annotations

import json
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.tenant.service import tenant_conn


VALID_DIRECTIONS = {"INBOUND", "OUTBOUND"}
VALID_STATUSES = {
    "QUEUED", "SCHEDULED", "RINGING", "CONNECTED", "ON_HOLD", "TRANSFERRED",
    "COMPLETED", "MISSED", "NO_ANSWER", "BUSY", "FAILED", "VOICEMAIL",
    "CANCELLED", "IN_PROGRESS",
}
VALID_AUTHORIZATION_BASIS = {"CUSTOMER_CONSENT", "CUSTOMER_REQUEST", "EXISTING_RELATIONSHIP", "OTHER"}


def _text(value: Any, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    clean = str(value).strip()
    if not clean:
        return None
    return clean[:max_len] if max_len else clean


def _normalize_phone(value: str) -> str:
    return re.sub(r"\D", "", value)


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or "").strip().lower() in {"true", "1", "yes", "on"}


def _normalize_call(data: dict[str, Any]) -> dict[str, Any]:
    direction = (_text(data.get("direction"), 16) or "").upper()
    if direction not in VALID_DIRECTIONS:
        raise ValueError("Choose inbound or outbound for this call.")

    name = _text(data.get("customer_name"), 180)
    if not name:
        raise ValueError("Customer name is required.")
    phone = _text(data.get("customer_phone"), 60)
    digits = _normalize_phone(phone or "")
    if not phone or len(digits) < 7 or len(digits) > 20 or not re.fullmatch(r"[+()\d\s.-]+", phone):
        raise ValueError("Enter a valid phone number with 7 to 20 digits.")

    status = (_text(data.get("status"), 24) or "COMPLETED").upper()
    if status not in VALID_STATUSES:
        raise ValueError("Choose a valid call status.")
    try:
        duration = int(data.get("duration_seconds") or 0)
        attempt_count = int(data.get("attempt_count") or 0)
        attempt_limit = int(data.get("attempt_limit") or 3)
    except (TypeError, ValueError):
        raise ValueError("Duration and attempt values must be whole numbers.")
    if duration < 0 or duration > 86400:
        raise ValueError("Call duration must be between 0 and 86400 seconds.")
    if attempt_limit < 1 or attempt_limit > 20 or attempt_count < 0 or attempt_count > attempt_limit:
        raise ValueError("Attempt count must be within the configured limit (1 to 20).")
    try:
        qa_score = float(data["qa_score"]) if data.get("qa_score") not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError("QA score must be between 0 and 100.")
    if qa_score is not None and not 0 <= qa_score <= 100:
        raise ValueError("QA score must be between 0 and 100.")

    timezone = _text(data.get("phone_timezone"), 80)
    if timezone:
        try:
            ZoneInfo(timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Choose a valid customer time zone.") from exc

    dialing_authorized = _bool(data.get("dialing_authorized"))
    authorization_basis = (_text(data.get("dialing_authorization_basis"), 80) or "").upper() or None
    opt_out = _bool(data.get("opt_out"))
    if direction == "OUTBOUND" and not dialing_authorized:
        raise ValueError("Outbound dialing requires recorded customer authorization.")
    if direction == "OUTBOUND" and authorization_basis not in VALID_AUTHORIZATION_BASIS:
        raise ValueError("Record the basis for the customer's outbound-call authorization.")
    if direction == "OUTBOUND" and opt_out:
        raise ValueError("This customer has opted out of outbound calls.")

    consent_notice_given = _bool(data.get("consent_notice_given"))
    recording_consent_obtained = _bool(data.get("recording_consent_obtained"))
    if (_text(data.get("recording_uri")) or _text(data.get("transcript_text")) or data.get("transcript_segments")) and not (consent_notice_given and recording_consent_obtained):
        raise ValueError("A recording or transcript requires both a disclosed notice and recorded customer consent.")
    raw_segments = data.get("transcript_segments") or []
    if not isinstance(raw_segments, list):
        raise ValueError("Transcript segments must be a list.")
    segments = []
    for segment in raw_segments[:5000]:
        if not isinstance(segment, dict):
            continue
        try:
            start = max(0, float(segment.get("start") or 0))
        except (TypeError, ValueError):
            start = 0
        try:
            end = max(start, float(segment.get("end") or start))
        except (TypeError, ValueError):
            end = start
        text = _text(segment.get("text"), 4000)
        if text:
            segments.append({"start": start, "end": end, "speaker": _text(segment.get("speaker"), 40), "text": text})

    return {
        "direction": direction,
        "customer_name": name,
        "customer_phone": phone,
        "status": status,
        "call_sid": _text(data.get("call_sid"), 160),
        "started_at": _text(data.get("started_at"), 80),
        "ended_at": _text(data.get("ended_at"), 80),
        "duration_seconds": duration,
        "routing_target": _text(data.get("routing_target"), 180),
        "consent_notice_given": consent_notice_given,
        "recording_consent_obtained": recording_consent_obtained,
        "disposition": _text(data.get("disposition"), 80),
        "transcript_text": _text(data.get("transcript_text"), 100000),
        "transcript_segments": segments,
        "transcript_uri": _text(data.get("transcript_uri"), 1000),
        "recording_uri": _text(data.get("recording_uri"), 1000),
        "summary": _text(data.get("summary"), 10000),
        "qa_score": qa_score,
        "retention_until": _text(data.get("retention_until"), 80),
        "campaign_name": _text(data.get("campaign_name"), 180),
        "lead_reference": _text(data.get("lead_reference"), 120),
        "dialing_authorized": dialing_authorized,
        "dialing_authorization_basis": authorization_basis,
        "dialing_authorized_at": _text(data.get("dialing_authorized_at"), 80),
        "phone_timezone": timezone,
        "attempt_count": 0 if direction == "OUTBOUND" else attempt_count,
        "attempt_limit": attempt_limit,
        "opt_out": opt_out,
        "scheduled_at": _text(data.get("scheduled_at"), 80),
        "notes": _text(data.get("notes"), 5000),
    }


CALL_COLUMNS = """id,direction,customer_name,customer_phone,status,call_sid,started_at,
    ended_at,duration_seconds,routing_target,consent_notice_given,recording_consent_obtained,disposition,summary,
    qa_score,retention_until,redacted_at,campaign_name,lead_reference,dialing_authorized,
    dialing_authorization_basis,dialing_authorized_at,phone_timezone,attempt_count,attempt_limit,opt_out,scheduled_at,notes,created_by,
    created_at,updated_at"""


def list_calls(
    tenant: dict[str, Any],
    *,
    q: str | None = None,
    direction: str | None = None,
    status: str | None = None,
    limit: int = 300,
) -> list[dict[str, Any]]:
    clauses = ["1=1"]
    params: list[Any] = []
    if q:
        term = f"%{q.strip()}%"
        clauses.append("(customer_name ILIKE %s OR customer_phone ILIKE %s OR notes ILIKE %s OR COALESCE(summary,'') ILIKE %s OR COALESCE(campaign_name,'') ILIKE %s)")
        params.extend([term, term, term, term, term])
    if direction:
        clean = direction.upper()
        if clean not in VALID_DIRECTIONS:
            raise ValueError("Invalid call direction.")
        clauses.append("direction=%s")
        params.append(clean)
    if status:
        clean = status.upper()
        if clean == "LIVE":
            clauses.append("status IN ('RINGING','CONNECTED','ON_HOLD','IN_PROGRESS')")
        elif clean in VALID_STATUSES:
            clauses.append("status=%s")
            params.append(clean)
        else:
            raise ValueError("Invalid call status.")
    params.append(max(1, min(int(limit or 300), 500)))
    with tenant_conn(tenant) as conn:
        return list(conn.execute(
            f"""SELECT {CALL_COLUMNS},
                       EXISTS(SELECT 1 FROM call_suppressions s
                              WHERE s.phone_normalized=regexp_replace(c.customer_phone,'[^0-9]','','g')) AS phone_suppressed
                FROM calls c WHERE {' AND '.join(clauses)}
                ORDER BY COALESCE(scheduled_at,started_at) DESC,created_at DESC LIMIT %s""",
            tuple(params),
        ).fetchall())


def call_stats(tenant: dict[str, Any], direction: str | None = None) -> dict[str, int]:
    params: tuple[Any, ...] = ()
    where = ""
    if direction:
        clean = direction.upper()
        if clean not in VALID_DIRECTIONS:
            raise ValueError("Invalid call direction.")
        where = "WHERE direction=%s"
        params = (clean,)
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            f"""SELECT COUNT(*) AS total,
                       COUNT(*) FILTER (WHERE status IN ('RINGING','CONNECTED','ON_HOLD','IN_PROGRESS')) AS live,
                       COUNT(*) FILTER (WHERE status='MISSED') AS missed,
                       COUNT(*) FILTER (WHERE status IN ('QUEUED','SCHEDULED')) AS queued,
                       COUNT(*) FILTER (WHERE status='COMPLETED') AS completed,
                       COUNT(*) FILTER (WHERE status='TRANSFERRED') AS transferred,
                       COUNT(*) FILTER (WHERE opt_out) AS opted_out,
                       COALESCE(SUM(attempt_count),0) AS attempts
                FROM calls {where}""",
            params,
        ).fetchone()
        suppressed = conn.execute("SELECT COUNT(*) AS count FROM call_suppressions").fetchone()
    stats = {key: int(row[key] or 0) for key in ("total", "live", "missed", "queued", "completed", "transferred", "attempts")}
    stats["opted_out"] = int(suppressed["count"] or 0)
    return stats


def create_call(tenant: dict[str, Any], user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    values = _normalize_call(data)
    with tenant_conn(tenant) as conn:
        if values["direction"] == "OUTBOUND":
            normalized = _normalize_phone(values["customer_phone"])
            suppressed = conn.execute(
                "SELECT 1 FROM call_suppressions WHERE phone_normalized=%s LIMIT 1",
                (normalized,),
            ).fetchone()
            if suppressed:
                raise ValueError("This number is on the do-not-call list.")
            prior = conn.execute(
                """SELECT COALESCE(SUM(attempt_count),0) AS count,MIN(attempt_limit) AS prior_limit FROM calls
                   WHERE direction='OUTBOUND'
                     AND regexp_replace(customer_phone,'[^0-9]','','g')=%s
                     AND COALESCE(campaign_name,'')=COALESCE(%s,'')
                     AND status NOT IN ('CANCELLED','FAILED','QUEUED','SCHEDULED')""",
                (normalized, values["campaign_name"]),
            ).fetchone()
            effective_limit = min(values["attempt_limit"], int(prior["prior_limit"] or values["attempt_limit"]))
            if int(prior["count"] or 0) >= effective_limit:
                raise ValueError("The maximum number of attempts has been reached for this campaign and phone number.")

        insert_values = {
            "direction": values["direction"],
            "customer_name": values["customer_name"],
            "customer_phone": values["customer_phone"],
            "status": values["status"],
            "call_sid": values["call_sid"],
            "started_at": values["started_at"],
            "ended_at": values["ended_at"],
            "duration_seconds": values["duration_seconds"],
            "routing_target": values["routing_target"],
            "consent_notice_given": values["consent_notice_given"],
            "recording_consent_obtained": values["recording_consent_obtained"],
            "disposition": values["disposition"],
            "transcript_text": values["transcript_text"],
            "transcript_segments": json.dumps(values["transcript_segments"]),
            "transcript_uri": values["transcript_uri"],
            "recording_uri": values["recording_uri"],
            "summary": values["summary"],
            "qa_score": values["qa_score"],
            "retention_until": values["retention_until"],
            "campaign_name": values["campaign_name"],
            "lead_reference": values["lead_reference"],
            "dialing_authorized": values["dialing_authorized"],
            "dialing_authorization_basis": values["dialing_authorization_basis"],
            "dialing_authorized_at": values["dialing_authorized_at"] or ("now" if values["dialing_authorized"] else None),
            "phone_timezone": values["phone_timezone"],
            "attempt_count": values["attempt_count"],
            "attempt_limit": values["attempt_limit"],
            "opt_out": values["opt_out"],
            "scheduled_at": values["scheduled_at"],
            "notes": values["notes"],
            "created_by": user_id,
        }
        timestamp_fields = {"ended_at", "retention_until", "scheduled_at", "dialing_authorized_at"}
        expressions = []
        for key in insert_values:
            if key == "started_at":
                expressions.append("COALESCE(%s::timestamptz,NOW())")
            elif key == "transcript_segments":
                expressions.append("%s::jsonb")
            elif key in timestamp_fields:
                expressions.append("CASE WHEN %s='now' THEN NOW() ELSE %s::timestamptz END" if key == "dialing_authorized_at" else "%s::timestamptz")
            else:
                expressions.append("%s")
        params = []
        for key, value in insert_values.items():
            if key == "dialing_authorized_at":
                params.extend([value, value])
            else:
                params.append(value)
        row = conn.execute(
            f"INSERT INTO calls({','.join(insert_values)}) VALUES({','.join(expressions)}) RETURNING id",
            tuple(params),
        ).fetchone()
        call_id = str(row["id"])
        if values["opt_out"]:
            conn.execute(
                """INSERT INTO call_suppressions(phone_normalized,phone_display,reason,source_call_id,created_by)
                   VALUES(%s,%s,'CUSTOMER_OPT_OUT',%s,%s)
                   ON CONFLICT(phone_normalized) DO NOTHING""",
                (_normalize_phone(values["customer_phone"]), values["customer_phone"], call_id, user_id),
            )
        conn.execute(
            "INSERT INTO tenant_audit_logs(user_id,action,details) VALUES(%s,'CALL_LOG_CREATED',%s::jsonb)",
            (user_id, json.dumps({"call_id": call_id, "direction": values["direction"], "status": values["status"]})),
        )
        return conn.execute(f"SELECT {CALL_COLUMNS} FROM calls WHERE id=%s", (call_id,)).fetchone()


def update_call_status(tenant: dict[str, Any], user_id: str, call_id: str, status: str) -> dict[str, Any] | None:
    clean = (_text(status, 24) or "").upper()
    if clean not in VALID_STATUSES:
        raise ValueError("Choose a valid call status.")
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            f"UPDATE calls SET status=%s,updated_at=NOW() WHERE id=%s RETURNING {CALL_COLUMNS}",
            (clean, call_id),
        ).fetchone()
        if row:
            conn.execute(
                "INSERT INTO tenant_audit_logs(user_id,action,details) VALUES(%s,'CALL_STATUS_CHANGED',%s::jsonb)",
                (user_id, json.dumps({"call_id": str(call_id), "status": clean})),
            )
        return row


def begin_outbound_attempt(tenant: dict[str, Any], user_id: str, call_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        call = conn.execute(
            """SELECT id,customer_name,customer_phone,campaign_name,attempt_count,attempt_limit,
                      dialing_authorized,opt_out,scheduled_at,status
               FROM calls WHERE id=%s AND direction='OUTBOUND' FOR UPDATE""",
            (call_id,),
        ).fetchone()
        if not call:
            return None
        normalized = _normalize_phone(str(call["customer_phone"]))
        lock_key = f"outbound:{normalized}:{call.get('campaign_name') or ''}"
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (lock_key,))
        suppressed = conn.execute(
            "SELECT 1 FROM call_suppressions WHERE phone_normalized=%s LIMIT 1",
            (normalized,),
        ).fetchone()
        if suppressed or call["opt_out"]:
            raise ValueError("This customer is opted out of outbound calls.")
        if not call["dialing_authorized"]:
            raise ValueError("Customer authorization is required before dialing.")
        retryable_statuses = {"QUEUED", "SCHEDULED", "FAILED", "NO_ANSWER", "BUSY"}
        if str(call.get("status") or "").upper() not in retryable_statuses:
            raise ValueError("This call cannot be dialed in its current status.")
        if call["scheduled_at"] and call["scheduled_at"] > conn.execute("SELECT NOW() AS now").fetchone()["now"]:
            raise ValueError("This call is scheduled for a later time in the customer's time zone.")
        prior = conn.execute(
            """SELECT COALESCE(SUM(attempt_count),0) AS count,MIN(attempt_limit) AS prior_limit FROM calls
               WHERE direction='OUTBOUND'
                 AND regexp_replace(customer_phone,'[^0-9]','','g')=%s
                 AND COALESCE(campaign_name,'')=COALESCE(%s,'')""",
            (normalized, call.get("campaign_name")),
        ).fetchone()
        effective_limit = min(int(call["attempt_limit"] or 0), int(prior["prior_limit"] or call["attempt_limit"] or 0))
        if int(prior["count"] or 0) >= effective_limit:
            raise ValueError("The maximum number of outbound attempts has been reached.")
        row = conn.execute(
            """UPDATE calls SET attempt_count=attempt_count+1,status='IN_PROGRESS',
                      started_at=NOW(),updated_at=NOW()
               WHERE id=%s RETURNING id,customer_name,customer_phone,attempt_count,attempt_limit,status""",
            (call_id,),
        ).fetchone()
        conn.execute(
            "INSERT INTO tenant_audit_logs(user_id,action,details) VALUES(%s,'OUTBOUND_CALL_ATTEMPTED',%s::jsonb)",
            (user_id, json.dumps({"call_id": str(call_id), "attempt": row["attempt_count"]})),
        )
        return row


def list_recordings(tenant: dict[str, Any], *, q: str | None = None, limit: int = 300) -> list[dict[str, Any]]:
    clauses = ["consent_notice_given AND recording_consent_obtained", "(recording_uri IS NOT NULL OR transcript_text IS NOT NULL OR transcript_segments<>'[]'::jsonb OR transcript_uri IS NOT NULL OR summary IS NOT NULL)", "(retention_until IS NULL OR retention_until>NOW())"]
    params: list[Any] = []
    if q:
        term = f"%{q.strip()}%"
        clauses.append("(customer_name ILIKE %s OR customer_phone ILIKE %s OR COALESCE(summary,'') ILIKE %s OR COALESCE(transcript_text,'') ILIKE %s OR transcript_segments::text ILIKE %s)")
        params.extend([term, term, term, term, term])
    params.append(max(1, min(int(limit or 300), 500)))
    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            f"""SELECT id,call_sid,direction,customer_name,customer_phone,started_at,ended_at,
                       duration_seconds,disposition,summary,qa_score,consent_notice_given,recording_consent_obtained,
                       retention_until,redacted_at,(recording_uri IS NOT NULL) AS has_recording,
                       (transcript_text IS NOT NULL OR transcript_segments<>'[]'::jsonb OR transcript_uri IS NOT NULL) AS has_transcript
                FROM calls WHERE {' AND '.join(clauses)} ORDER BY started_at DESC LIMIT %s""",
            tuple(params),
        ).fetchall()
        return list(rows)


def get_recording_detail(tenant: dict[str, Any], user_id: str, call_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """SELECT id,call_sid,direction,customer_name,customer_phone,started_at,ended_at,
                      duration_seconds,disposition,summary,qa_score,transcript_text,transcript_segments,
                      consent_notice_given,recording_consent_obtained,retention_until,redacted_at,
                      (recording_uri IS NOT NULL) AS has_recording
               FROM calls WHERE id=%s AND consent_notice_given AND recording_consent_obtained
                 AND (recording_uri IS NOT NULL OR transcript_text IS NOT NULL OR transcript_segments<>'[]'::jsonb OR transcript_uri IS NOT NULL OR summary IS NOT NULL)
                 AND (retention_until IS NULL OR retention_until>NOW())""",
            (call_id,),
        ).fetchone()
        if row:
            conn.execute(
                "INSERT INTO call_recording_access_log(call_id,user_id,action) VALUES(%s,%s,'VIEW')",
                (call_id, user_id),
            )
        return row


def get_recording_media_uri(tenant: dict[str, Any], user_id: str, call_id: str) -> str | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """SELECT recording_uri FROM calls
               WHERE id=%s AND consent_notice_given AND recording_consent_obtained
                 AND recording_uri IS NOT NULL AND (retention_until IS NULL OR retention_until>NOW())""",
            (call_id,),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "INSERT INTO call_recording_access_log(call_id,user_id,action) VALUES(%s,%s,'PLAY')",
            (call_id, user_id),
        )
        return str(row["recording_uri"])


def redact_recording(tenant: dict[str, Any], user_id: str, call_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """UPDATE calls SET transcript_text=NULL,transcript_segments='[]'::jsonb,transcript_uri=NULL,recording_uri=NULL,
                       summary=NULL,redacted_at=NOW(),updated_at=NOW()
               WHERE id=%s AND consent_notice_given AND recording_consent_obtained
                 AND (recording_uri IS NOT NULL OR transcript_text IS NOT NULL OR transcript_segments<>'[]'::jsonb OR transcript_uri IS NOT NULL OR summary IS NOT NULL)
               RETURNING id""",
            (call_id,),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "INSERT INTO call_recording_access_log(call_id,user_id,action) VALUES(%s,%s,'REDACT')",
            (call_id, user_id),
        )
        conn.execute(
            "INSERT INTO tenant_audit_logs(user_id,action,details) VALUES(%s,'CALL_RECORD_REDACTED',%s::jsonb)",
            (user_id, json.dumps({"call_id": str(call_id)})),
        )
        return {"id": str(row["id"]), "redacted": True}
