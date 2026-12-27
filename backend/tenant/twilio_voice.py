from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import math
import re
import struct
from typing import Any
from urllib.parse import urlsplit
import wave
from xml.sax.saxutils import escape

import httpx

from backend.core.config import settings
from backend.tenant.service import tenant_conn


class TwilioVoiceError(ValueError):
    pass


def status() -> dict[str, Any]:
    required = [("TWILIO_ACCOUNT_SID", settings.twilio_account_sid),
                ("TWILIO_AUTH_TOKEN", settings.twilio_auth_token),
                ("TWILIO_PUBLIC_BASE_URL", settings.twilio_public_base_url),
                ("TWILIO_FROM_NUMBER", settings.twilio_from_number)]
    configured = all(value for _, value in required)
    return {
        "configured": configured,
        "provider": "Twilio Programmable Voice",
        "trial_mode": settings.twilio_trial_mode,
        "from_number": settings.twilio_from_number if configured else None,
        "webhook_base_url": settings.twilio_public_base_url if configured else None,
        "missing": [] if configured else [name for name, value in required if not value],
    }


def _require_configured() -> None:
    if not status()["configured"]:
        raise TwilioVoiceError("Twilio is not configured. Set the Twilio environment variables and restart the app.")


def webhook_url(path: str) -> str:
    _require_configured()
    return f"{settings.twilio_public_base_url}{path}"


def validate_signature(url: str, params: dict[str, str], signature: str | None) -> bool:
    """Validate Twilio's X-Twilio-Signature for URL-encoded webhook fields."""
    if not settings.twilio_auth_token or not signature:
        return False
    canonical = url + "".join(key + str(params[key]) for key in sorted(params))
    digest = hmac.new(settings.twilio_auth_token.encode(), canonical.encode(), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, signature)


def _phone(value: str) -> str:
    clean = str(value or "").strip()
    if not re.fullmatch(r"\+[0-9\s().-]+", clean):
        raise TwilioVoiceError("Phone numbers must use E.164 format, for example +14155550123.")
    normalized = re.sub(r"[\s().-]", "", clean)
    if not re.fullmatch(r"\+[1-9]\d{6,14}", normalized):
        raise TwilioVoiceError("Phone numbers must use E.164 format, for example +14155550123.")
    return normalized


def start_outbound(tenant: dict[str, Any], call: dict[str, Any]) -> dict[str, Any]:
    _require_configured()
    to_number = _phone(str(call.get("customer_phone") or ""))
    call_id = str(call["id"])
    slug = str(tenant["slug"])
    root = f"/voice/twilio/{slug}"
    # Route trial and upgraded calls through AgentOS TwiML so both use the
    # same consent-gated Brain conversation. Trial restrictions still apply.
    twiml_url = webhook_url(f"{root}/outbound/{call_id}")
    callback = webhook_url(f"{root}/status/{call_id}")
    with tenant_conn(tenant) as conn:
        session = conn.execute("SELECT brain_session_id FROM calls WHERE id=%s", (call_id,)).fetchone()
        session_id = session.get("brain_session_id") if session else None
        if not session_id:
            brain_session = conn.execute(
                """INSERT INTO brain_sessions(customer_name,channel,direction,status,identity_json,state_json,last_message_at,expires_at)
                   VALUES(%s,'VOICE','OUTBOUND','ACTIVE',%s::jsonb,%s::jsonb,NOW(),NOW()+INTERVAL '30 days') RETURNING id""",
                (call.get("customer_name"), json.dumps({"full_name": call.get("customer_name"), "phone": to_number, "entry_verified": True}),
                 json.dumps({"customer_name": call.get("customer_name"), "customer_phone": to_number})),
            ).fetchone()
            session_id = brain_session["id"]
            conn.execute("UPDATE calls SET brain_session_id=%s,updated_at=NOW() WHERE id=%s", (session_id, call_id))
    url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Calls.json"
    payload = {
        "To": to_number,
        "From": _phone(settings.twilio_from_number),
        "Url": twiml_url,
        "Method": "POST",
        "StatusCallback": callback,
        "StatusCallbackMethod": "POST",
        "StatusCallbackEvent": ["initiated", "ringing", "answered", "completed"],
    }
    try:
        response = httpx.post(url, data=payload, auth=(settings.twilio_account_sid, settings.twilio_auth_token), timeout=15)
    except httpx.HTTPError as exc:
        raise TwilioVoiceError(f"Could not reach Twilio: {exc.__class__.__name__}.") from exc
    if response.is_error:
        try:
            detail = response.json().get("message")
        except Exception:
            detail = None
        raise TwilioVoiceError(detail or f"Twilio rejected the call request (HTTP {response.status_code}).")
    data = response.json()
    sid = str(data.get("sid") or "")
    if not sid:
        raise TwilioVoiceError("Twilio accepted the request without returning a call reference.")
    with tenant_conn(tenant) as conn:
        conn.execute("UPDATE calls SET call_sid=%s,brain_session_id=%s,updated_at=NOW() WHERE id=%s", (sid, session_id, call_id))
    return {"call_sid": sid, "status": str(data.get("status") or "queued"), "trial_mode": settings.twilio_trial_mode}


def xml_response(inner: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{inner}</Response>'


def recording_beep_wav() -> bytes:
    """Create a short, standard WAV tone for the post-consent recording cue."""
    sample_rate = 8000
    duration = 0.35
    frequency = 1000
    amplitude = 0.22
    frame_count = int(sample_rate * duration)
    frames = b"".join(
        struct.pack("<h", int(amplitude * 32767 * math.sin(2 * math.pi * frequency * index / sample_rate)))
        for index in range(frame_count)
    )
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(frames)
    return output.getvalue()


def say(text: str, *, gather: bool = False, action: str | None = None) -> str:
    safe = escape(text)
    if gather and action:
        return (f'<Gather input="speech dtmf" numDigits="1" timeout="6" speechTimeout="auto" '
                f'action="{escape(action, {chr(34): "&quot;"})}" method="POST"><Say>{safe}</Say></Gather>'
                '<Say>I did not receive a response. Goodbye.</Say><Hangup/>')
    return f"<Say>{safe}</Say><Hangup/>"


def _voice_state(tenant: dict[str, Any], call_id: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute("SELECT id,direction,call_sid,customer_name,customer_phone,status,consent_notice_given,recording_consent_obtained,voice_state_json,transcript_text,brain_session_id FROM calls WHERE id=%s", (call_id,)).fetchone()
    if not row:
        return None
    return dict(row), dict(row.get("voice_state_json") or {})


def upsert_inbound(tenant: dict[str, Any], *, call_sid: str, caller: str, called: str) -> dict[str, Any]:
    caller = str(caller or "Unknown caller")[:60]
    called = str(called or "")[:60]
    with tenant_conn(tenant) as conn:
        row = conn.execute("SELECT id,direction,call_sid,customer_name,customer_phone,status,consent_notice_given,recording_consent_obtained,voice_state_json,transcript_text,brain_session_id FROM calls WHERE call_sid=%s", (call_sid,)).fetchone()
        if row:
            return dict(row)
        brain_session = conn.execute(
            """INSERT INTO brain_sessions(customer_name,channel,direction,status,identity_json,state_json,last_message_at,expires_at)
               VALUES(%s,'VOICE','INBOUND','ACTIVE',%s::jsonb,%s::jsonb,NOW(),NOW()+INTERVAL '30 days') RETURNING id""",
            (caller, json.dumps({"full_name": caller, "phone": caller, "entry_verified": True}),
             json.dumps({"customer_name": caller, "customer_phone": caller})),
        ).fetchone()
        row = conn.execute(
            """INSERT INTO calls(direction,customer_name,customer_phone,status,call_sid,started_at,routing_target,notes,created_by,brain_session_id)
               VALUES('INBOUND',%s,%s,'CONNECTED',%s,NOW(),%s,'Twilio voice test call',NULL,%s)
               RETURNING id,direction,call_sid,customer_name,customer_phone,status,consent_notice_given,recording_consent_obtained,voice_state_json,transcript_text,brain_session_id""",
            (caller, caller, call_sid, called or None, brain_session["id"]),
        ).fetchone()
        return dict(row)


def grant_speech_consent(tenant: dict[str, Any], call_id: str) -> bool:
    with tenant_conn(tenant) as conn:
        row = conn.execute("UPDATE calls SET consent_notice_given=TRUE,recording_consent_obtained=TRUE,status='CONNECTED',updated_at=NOW() WHERE id=%s RETURNING id", (call_id,)).fetchone()
    return bool(row)


def start_call_recording(call_sid: str, callback_url: str) -> None:
    """Start a Twilio recording only after the caller has explicitly consented."""
    _require_configured()
    if not re.fullmatch(r"CA[0-9a-fA-F]{32}", str(call_sid or "")):
        raise TwilioVoiceError("The call reference is invalid; recording was not started.")
    url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Calls/{call_sid}/Recordings.json"
    payload = {
        "RecordingStatusCallback": callback_url,
        "RecordingStatusCallbackMethod": "POST",
        "RecordingStatusCallbackEvent": "completed absent",
        "RecordingChannels": "dual",
        "RecordingTrack": "both",
    }
    try:
        response = httpx.post(url, data=payload, auth=(settings.twilio_account_sid, settings.twilio_auth_token), timeout=15)
    except httpx.HTTPError as exc:
        raise TwilioVoiceError("Twilio could not start call recording.") from exc
    if response.is_error:
        try:
            detail = response.json().get("message")
        except Exception:
            detail = None
        raise TwilioVoiceError(detail or f"Twilio could not start call recording (HTTP {response.status_code}).")
    try:
        recording_sid = str(response.json().get("sid") or "")
    except Exception:
        recording_sid = ""
    if not re.fullmatch(r"RE[0-9a-fA-F]{32}", recording_sid):
        raise TwilioVoiceError("Twilio did not confirm that call recording started.")


def save_recording_pointer(tenant: dict[str, Any], call_id: str, *, call_sid: str, recording_sid: str, status: str) -> bool:
    if status != "completed" or not re.fullmatch(r"RE[0-9a-fA-F]{32}", str(recording_sid or "")):
        return False
    if not re.fullmatch(r"CA[0-9a-fA-F]{32}", str(call_sid or "")):
        return False
    uri = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Recordings/{recording_sid}"
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """UPDATE calls SET recording_uri=%s,updated_at=NOW()
               WHERE id=%s AND call_sid=%s AND consent_notice_given=TRUE AND recording_consent_obtained=TRUE
                 AND redacted_at IS NULL
               RETURNING id""",
            (uri, call_id, call_sid),
        ).fetchone()
    return bool(row)


def fetch_recording_media(recording_uri: str) -> bytes:
    parsed = urlsplit(str(recording_uri or ""))
    match = re.fullmatch(
        rf"/2010-04-01/Accounts/{re.escape(settings.twilio_account_sid)}/Recordings/(RE[0-9a-fA-F]{{32}})",
        parsed.path,
    )
    if parsed.hostname != "api.twilio.com" or parsed.scheme != "https" or not match:
        raise TwilioVoiceError("The saved recording reference is invalid.")
    media_url = f"https://api.twilio.com{parsed.path}.mp3"
    try:
        response = httpx.get(media_url, auth=(settings.twilio_account_sid, settings.twilio_auth_token), timeout=30, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise TwilioVoiceError("Could not retrieve the call recording from Twilio.") from exc
    if response.is_error:
        raise TwilioVoiceError(f"Twilio could not retrieve the call recording (HTTP {response.status_code}).")
    return response.content


def begin_voice_turn(tenant: dict[str, Any], call_id: str, utterance: str) -> bool:
    with tenant_conn(tenant) as conn:
        row = conn.execute("SELECT consent_notice_given,recording_consent_obtained,voice_state_json FROM calls WHERE id=%s FOR UPDATE", (call_id,)).fetchone()
        if not row or not (row["consent_notice_given"] and row["recording_consent_obtained"]):
            return False
        voice = dict(row.get("voice_state_json") or {})
        if voice.get("pending"):
            return False
        voice["pending"] = True
        voice["pending_utterance"] = utterance[:5000]
        conn.execute("UPDATE calls SET voice_state_json=%s::jsonb,updated_at=NOW() WHERE id=%s", (json.dumps(voice), call_id))
        return True


def save_turn(tenant: dict[str, Any], call_id: str, *, user_text: str, brain_reply: str, state: dict[str, Any]) -> None:
    with tenant_conn(tenant) as conn:
        row = conn.execute("SELECT consent_notice_given,recording_consent_obtained,voice_state_json,transcript_text FROM calls WHERE id=%s FOR UPDATE", (call_id,)).fetchone()
        if not row or not (row["consent_notice_given"] and row["recording_consent_obtained"]):
            raise TwilioVoiceError("Speech was not stored because customer consent was not recorded.")
        voice = dict(row.get("voice_state_json") or {})
        history = list(voice.get("history") or [])[-20:]
        history.extend([{"role": "CUSTOMER", "content": user_text}, {"role": "ASSISTANT", "content": brain_reply}])
        updated_voice = {"history": history, "state": state}
        if voice.get("recording_turn_count") is not None:
            updated_voice["recording_turn_count"] = voice["recording_turn_count"]
        transcript = str(row.get("transcript_text") or "")
        addition = f"Customer: {user_text}\nAssistant: {brain_reply}"
        combined = f"{transcript}\n{addition}".strip()[-100000:]
        conn.execute("UPDATE calls SET voice_state_json=%s::jsonb,transcript_text=%s,summary=%s,updated_at=NOW() WHERE id=%s",
                     (json.dumps(updated_voice, default=str), combined, brain_reply[:10000], call_id))
        session_id = conn.execute("SELECT brain_session_id FROM calls WHERE id=%s", (call_id,)).fetchone()["brain_session_id"]
        if session_id:
            conn.execute("INSERT INTO brain_messages(session_id,role,content,metadata) VALUES(%s,'CUSTOMER',%s,%s::jsonb),(%s,'ASSISTANT',%s,%s::jsonb)",
                         (session_id, user_text, json.dumps({"channel": "VOICE", "consent": True}),
                          session_id, brain_reply, json.dumps({"channel": "VOICE", "consent": True})))
            conn.execute("UPDATE brain_sessions SET state_json=%s::jsonb,last_message_at=NOW(),updated_at=NOW() WHERE id=%s",
                         (json.dumps(state, default=str), session_id))


def update_status(tenant: dict[str, Any], call_id: str, *, call_sid: str, provider_status: str, duration: str | None = None) -> None:
    status_map = {"queued": "QUEUED", "initiated": "IN_PROGRESS", "ringing": "RINGING", "in-progress": "CONNECTED", "completed": "COMPLETED", "busy": "BUSY", "failed": "FAILED", "no-answer": "NO_ANSWER", "canceled": "CANCELLED"}
    status_value = status_map.get(str(provider_status or "").lower())
    if not status_value:
        return
    try:
        seconds = max(0, min(86400, int(duration or 0)))
    except (TypeError, ValueError):
        seconds = 0
    with tenant_conn(tenant) as conn:
        conn.execute("""UPDATE calls SET status=%s,call_sid=COALESCE(call_sid,%s),
                    ended_at=CASE WHEN %s IN ('COMPLETED','BUSY','FAILED','NO_ANSWER','CANCELLED') THEN NOW() ELSE ended_at END,
                    duration_seconds=CASE WHEN %s>0 THEN %s ELSE duration_seconds END,updated_at=NOW()
                    WHERE id=%s AND (call_sid=%s OR call_sid IS NULL)""",
                     (status_value, call_sid, status_value, seconds, seconds, call_id, call_sid))


def update_status_by_sid(tenant: dict[str, Any], *, call_sid: str, provider_status: str, duration: str | None = None) -> None:
    status_map = {"queued": "QUEUED", "initiated": "IN_PROGRESS", "ringing": "RINGING", "in-progress": "CONNECTED", "completed": "COMPLETED", "busy": "BUSY", "failed": "FAILED", "no-answer": "NO_ANSWER", "canceled": "CANCELLED"}
    status_value = status_map.get(str(provider_status or "").lower())
    if not status_value or not call_sid:
        return
    try:
        seconds = max(0, min(86400, int(duration or 0)))
    except (TypeError, ValueError):
        seconds = 0
    with tenant_conn(tenant) as conn:
        conn.execute("""UPDATE calls SET status=%s,
                    ended_at=CASE WHEN %s IN ('COMPLETED','BUSY','FAILED','NO_ANSWER','CANCELLED') THEN NOW() ELSE ended_at END,
                    duration_seconds=CASE WHEN %s>0 THEN %s ELSE duration_seconds END,updated_at=NOW()
                    WHERE call_sid=%s""",
                     (status_value, status_value, seconds, seconds, call_sid))


def resolve_credentials(tenant: dict[str, Any]) -> dict[str, Any]:
    """Resolve per-tenant BYON Twilio/SIP credentials first, falling back to server .env."""
    from backend.tenant import channel_service

    byon = channel_service.get_voice_channel_with_secret(tenant)
    if byon and byon.get("phone_number"):
        cfg = byon.get("config") or {}
        creds = byon.get("credentials") or {}
        sid = str(cfg.get("account_sid") or settings.twilio_account_sid or "").strip()
        tok = str(creds.get("auth_token") or settings.twilio_auth_token or "").strip()
        return {
            "configured": bool(sid and tok and byon["phone_number"]),
            "account_sid": sid,
            "auth_token": tok,
            "from_number": str(byon["phone_number"]),
            "base_url": settings.twilio_public_base_url,
            "source": "tenant_byon",
        }
    return {
        "configured": status()["configured"],
        "account_sid": settings.twilio_account_sid,
        "auth_token": settings.twilio_auth_token,
        "from_number": settings.twilio_from_number,
        "base_url": settings.twilio_public_base_url,
        "source": "server_env",
    }


def stream_twiml(ws_url: str, *, notice_text: str | None = None) -> str:
    """Return TwiML that plays an optional consent notice and bridges audio to Gemini Live via Media Streams."""
    say_block = f'<Say voice="Polly.Joanna">{escape(notice_text)}</Say>' if notice_text else ""
    safe_ws = escape(ws_url, {'"': "&quot;"})
    return xml_response(f'{say_block}<Connect><Stream url="{safe_ws}" /></Connect>')


def auto_dial_queued(tenant: dict[str, Any], *, limit: int = 5) -> dict[str, Any]:
    """Automatically place Twilio outbound calls for authorized, non-opted-out queued calls."""
    creds = resolve_credentials(tenant)
    if not creds["configured"]:
        raise TwilioVoiceError("Connect a Twilio / BYON Voice number in Channels & Phones (or .env) before auto-dialing.")
    safe_limit = max(1, min(int(limit or 5), 20))
    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            """
            SELECT id, customer_name, customer_phone, status, attempt_count, attempt_limit
            FROM calls
            WHERE direction='OUTBOUND'
              AND status IN ('QUEUED', 'SCHEDULED')
              AND dialing_authorized=TRUE
              AND opt_out=FALSE
              AND attempt_count < attempt_limit
              AND (scheduled_at IS NULL OR scheduled_at <= NOW())
            ORDER BY COALESCE(scheduled_at, created_at) ASC
            LIMIT %s
            """,
            (safe_limit,),
        ).fetchall()
    started = []
    errors = []
    for row in rows:
        try:
            res = start_outbound(tenant, dict(row))
            with tenant_conn(tenant) as conn:
                conn.execute(
                    "UPDATE calls SET status='IN_PROGRESS', attempt_count=attempt_count+1, updated_at=NOW() WHERE id=%s",
                    (row["id"],),
                )
            started.append({"call_id": str(row["id"]), **res})
        except Exception as exc:
            errors.append({"call_id": str(row["id"]), "error": str(exc)})
    return {"attempted": len(rows), "started": started, "errors": errors}



