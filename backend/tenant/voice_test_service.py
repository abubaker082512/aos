from __future__ import annotations

import base64
import json
import logging
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from backend.brain import agent_runtime
from backend.brain.provider_config import get_provider_config
from backend.tenant import local_voice, twilio_voice
from backend.tenant.service import tenant_conn


class VoiceTestError(ValueError):
    pass


logger = logging.getLogger(__name__)


def local_brain_status(tenant: dict[str, Any]) -> dict[str, Any]:
    """Report whether the tenant's configured AI Brain provider is enabled and ready for voice tests."""
    try:
        config = get_provider_config(tenant)
        provider = str(config.get("provider") or "").strip().lower()
        model = str(config.get("model") or "").strip()
        enabled = bool(config.get("enabled", True))
        if provider == "ollama":
            endpoint = str(config.get("endpoint") or "http://127.0.0.1:11434/api/generate")
            parsed_ep = urlsplit(endpoint)
            ready = enabled and parsed_ep.scheme in {"http", "https"} and bool(parsed_ep.hostname)
        else:
            ready = enabled and bool(provider) and bool(config.get("has_api_key"))
    except Exception:
        provider = ""
        model = ""
        ready = False
    return {
        "ready": ready,
        "message": (
            f"Connected to your configured Workspace AI Brain ({provider} · {model})."
            if ready else
            "Configure an enabled AI Brain provider (Gemini, OpenAI, Anthropic, or Ollama) in AI Brain settings before starting."
        ),
    }


def _require_local_brain(tenant: dict[str, Any]) -> None:
    if not local_brain_status(tenant)["ready"]:
        raise VoiceTestError(
            "AI Brain is not configured or enabled. Configure a provider in AI Brain settings, then retry."
        )


def _opening_greeting(business_name: str, customer_name: str, direction: str, language: str) -> str:
    biz = business_name or "AgentOS Real Estate"
    first = (customer_name or "").strip().split(" ")[0] if customer_name else ""
    lang = str(language or "en-US").lower()
    is_out = str(direction or "INBOUND").upper() == "OUTBOUND"
    if lang.startswith("ar"):
        if is_out:
            return f"مرحباً {first or 'بك'}، معك المساعد العقاري الذكي من {biz} بخصوص استفسارك العقاري. هل الوقت مناسب الآن للحديث لدقيقة؟"
        return f"أهلاً بك في {biz}! أنا المساعد العقاري الذكي. كيف يمكنني مساعدتك اليوم؟"
    if lang.startswith("ur"):
        if is_out:
            return f"السلام علیکم {first or 'جناب'}، میں {biz} کا اے آئی پراپرٹی اسسٹنٹ بول رہا ہوں۔ کیا ابھی آپ کے پاس بات کرنے کے لیے ایک منٹ ہے؟"
        return f"السلام علیکم! {biz} میں خوش آمدید۔ میں آپ کا اے آئی پراپرٹی اسسٹنٹ ہوں، بتائیے میں آپ کی کیا مدد کر سکتا ہوں؟"
    if is_out:
        who = f" {first}" if first and first.lower() not in {"apex", "owner"} else ""
        return f"Hello{who}, this is the AI real estate assistant calling from {biz} regarding your property enquiry. Is now a good time to chat for a quick minute?"
    return f"Hello! Thank you for calling {biz}. I am your AI real estate assistant. How can I help you today?"


def _transcribe_with_gemini(tenant: dict[str, Any], audio: bytes, language: str = "en-US") -> str:
    cfg = get_provider_config(tenant, include_secret=True)
    api_key = cfg.get("api_key")
    if not api_key or str(cfg.get("provider") or "").lower() != "gemini":
        raise VoiceTestError("Gemini API key is required for cloud speech transcription when local Whisper is not installed.")
    model = str(cfg.get("model") or "gemini-flash-lite-latest")
    b64_audio = base64.b64encode(audio).decode("ascii")
    payload = {
        "contents": [{
            "parts": [
                {"text": (
                    f"Transcribe the user's spoken audio accurately in its original language (hint: {language}, supports English, Arabic, Urdu, Roman Urdu). "
                    "Domain vocabulary (Dubai real estate): Dubai Marina, Business Bay, Downtown Dubai, Palm Jumeirah, JBR, JVC, Dubai Hills, Arabian Ranches, "
                    "Paramount Tower, Aurora Tower, Shemes Tower, AED, dirhams, BHK, studio, apartment, villa, townhouse, viewing, rent, buy. "
                    "Correct obvious phonetic slips such as 'Business Way' -> 'Business Bay' and 'rumps/dams' -> 'dirhams'. "
                    "Return ONLY the exact spoken words with no extra commentary. If no speech is audible, return an empty string."
                )},
                {"inline_data": {"mime_type": "audio/wav", "data": b64_audio}},
            ]
        }],
        "generationConfig": {
            "temperature": 0.0,
            "maxOutputTokens": 256,
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    models = ["gemini-3.1-flash-lite"] + [m for m in (model, "gemini-flash-lite-latest") if m != "gemini-3.1-flash-lite"]
    for m in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{quote(m, safe='')}:generateContent"
        req_payload = dict(payload)
        req_cfg = dict(payload["generationConfig"])
        if "3.1-flash-lite" not in m:
            req_cfg.pop("thinkingConfig", None)
        req_payload["generationConfig"] = req_cfg
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(url, headers=headers, json=req_payload)
        except httpx.HTTPError:
            continue
        if 200 <= resp.status_code < 300:
            data = resp.json()
            parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if not text:
                raise VoiceTestError("No clear speech was detected in your recording. Please speak closer to your microphone and try again.")
            return text
    raise VoiceTestError("Cloud speech transcription is temporarily busy. Please speak again or type below.")


def transcribe_audio(audio: bytes, tenant: dict[str, Any] | None = None, language: str = "en-US") -> str:
    if local_voice.status().get("ready"):
        try:
            return local_voice.transcribe(audio)
        except local_voice.LocalVoiceError as exc:
            if not tenant:
                raise VoiceTestError(str(exc)) from exc
    if tenant:
        return _transcribe_with_gemini(tenant, audio, language=language)
    raise VoiceTestError("Speech transcription is not available.")


def synthesize_speech(text: str) -> str | None:
    if not local_voice.status().get("ready"):
        return None
    try:
        audio = local_voice.synthesize(text)
    except local_voice.LocalVoiceError:
        return None
    return base64.b64encode(audio).decode("ascii")


def start_session(
    tenant: dict[str, Any], user: dict[str, Any], *,
    customer_name: str, customer_phone: str = "", customer_email: str = "",
    consent_to_recording: bool = False,
    direction: str = "INBOUND",
    language: str = "en-US",
) -> dict[str, Any]:
    _require_local_brain(tenant)
    if not consent_to_recording:
        raise VoiceTestError("Confirm consent to save the audio recording and transcript before starting.")
    call_direction = "OUTBOUND" if str(direction or "").strip().upper() == "OUTBOUND" else "INBOUND"
    call_language = str(language or "en-US").strip()[:20] or "en-US"
    name = str(customer_name or "").strip()[:180]
    phone = str(customer_phone or "").strip()[:60]
    email = str(customer_email or "").strip()[:220]
    if not name:
        raise VoiceTestError("Enter a customer name to start the voice test.")

    # Reuse a CRM lead when the test identity matches one so the normal runtime
    # can load that customer's saved memory and history.
    with tenant_conn(tenant) as conn:
        lead = None
        has_leads = bool(conn.execute(
            "SELECT to_regclass('public.leads') IS NOT NULL AS present"
        ).fetchone()["present"])
        if (phone or email) and has_leads:
            lead = conn.execute(
                """SELECT id,full_name,phone,email FROM leads
                   WHERE status='ACTIVE' AND (
                     (%s<>'' AND regexp_replace(COALESCE(phone,''),'[^0-9]','','g')=
                       regexp_replace(%s,'[^0-9]','','g')) OR
                     (%s<>'' AND LOWER(COALESCE(email,''))=LOWER(%s)))
                   ORDER BY updated_at DESC LIMIT 1""",
                (phone, phone, email, email),
            ).fetchone()
        lead_id = str(lead["id"]) if lead else None
        if lead:
            name = str(lead.get("full_name") or name)[:180]
            phone = phone or str(lead.get("phone") or "")
            email = email or str(lead.get("email") or "")

        opening = _opening_greeting(str(tenant.get("business_name") or ""), name, call_direction, call_language)
        identity = {"full_name": name, "phone": phone, "email": email,
                    "entry_verified": True, "browser_voice_test": True}
        state = {"customer_name": name, "customer_phone": phone,
                 "customer_email": email, "browser_voice_test": True,
                 "call_direction": call_direction, "call_language": call_language}
        session = conn.execute(
            """INSERT INTO brain_sessions(created_by,customer_name,channel,direction,status,
                       identity_json,state_json,last_message_at,expires_at,linked_lead_id)
               VALUES(%s,%s,'VOICE',%s,'ACTIVE',%s::jsonb,%s::jsonb,NOW(),
                      NOW()+INTERVAL '30 days',%s) RETURNING id""",
            (str(user["id"]), name, call_direction, json.dumps(identity), json.dumps(state), lead_id),
        ).fetchone()
        conn.execute(
            "INSERT INTO brain_messages(session_id, role, content) VALUES(%s, 'ASSISTANT', %s)",
            (str(session["id"]), opening),
        )
        initial_history = [{"role": "ASSISTANT", "content": opening}]
        call = conn.execute(
            """INSERT INTO calls(direction,customer_name,customer_phone,status,started_at,
                       notes,created_by,consent_notice_given,recording_consent_obtained,
                       campaign_name,brain_session_id,voice_state_json)
               VALUES(%s,%s,%s,'IN_PROGRESS',NOW(),%s,%s,TRUE,TRUE,
                      'AGENTOS_BROWSER_VOICE_TEST',%s,%s::jsonb) RETURNING id""",
            (call_direction, name, phone or 'Browser voice test',
             f'Browser {call_direction.lower()} live voice call. Consent confirmed.',
             str(user["id"]), str(session["id"]), json.dumps({"history": initial_history, "state": state})),
        ).fetchone()
    return {"call_id": str(call["id"]), "session_id": str(session["id"]),
            "direction": call_direction, "language": call_language,
            "opening_greeting": opening,
            "customer_name": name, "customer_phone": phone, "customer_email": email}


def run_turn(
    tenant: dict[str, Any], user: dict[str, Any], *, call_id: str, message: str,
) -> dict[str, Any]:
    _require_local_brain(tenant)
    text = str(message or "").strip()
    if not text or len(text) > 5000:
        raise VoiceTestError("Say or enter a message up to 5,000 characters.")
    try:
        item = twilio_voice._voice_state(tenant, call_id)
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "22P02":
            item = None
        else:
            raise
    if not item:
        raise VoiceTestError("Voice test session was not found.")
    call, voice = item
    with tenant_conn(tenant) as conn:
        owner = conn.execute(
            """SELECT created_by,campaign_name FROM calls WHERE id=%s""",
            (call_id,),
        ).fetchone()
    if (not owner or str(owner.get("created_by")) != str(user["id"])
            or owner.get("campaign_name") != "AGENTOS_BROWSER_VOICE_TEST"):
        raise VoiceTestError("This voice test session is not available to your account.")
    if not twilio_voice.begin_voice_turn(tenant, call_id, text):
        raise VoiceTestError("This voice test could not start a turn. Please retry.")
    try:
        with tenant_conn(tenant) as conn:
            session_identity = conn.execute(
                "SELECT linked_lead_id,identity_json FROM brain_sessions WHERE id=%s",
                (call["brain_session_id"],),
            ).fetchone() or {}
        result = agent_runtime.run_turn(
            tenant=tenant,
            session={
                "id": str(call["brain_session_id"]),
                "linked_lead_id": session_identity.get("linked_lead_id"),
                "customer_name": call["customer_name"],
                "identity_json": dict(session_identity.get("identity_json") or {}),
                "channel": "VOICE", "direction": str(call.get("direction") or "INBOUND"),
            },
            current_state=dict(voice.get("state") or {"customer_phone": call["customer_phone"]}),
            history=list(voice.get("history") or []),
            customer_message=text,
        )
        reply = str(result.get("brain_reply") or
                    "I could not find a reliable answer just now. Would you like our team to follow up?")[:5000]
        twilio_voice.save_turn(tenant, call_id, user_text=text, brain_reply=reply,
                               state=dict(result.get("state") or {}))
        return {"reply": reply, "call_id": call_id,
                "speech_audio": synthesize_speech(reply),
                "speech_audio_mime": "audio/wav"}
    except Exception:
        twilio_voice.save_turn(
            tenant, call_id, user_text=text,
            brain_reply="I am sorry, I could not retrieve that information just now. Please try again.",
            state=dict(voice.get("state") or {}),
        )
        return {"reply": "I am sorry, I could not retrieve that information just now. Please try again.",
                "call_id": call_id, "speech_audio": None,
                "speech_audio_mime": "audio/wav"}


def run_audio_turn(
    tenant: dict[str, Any], user: dict[str, Any], *, call_id: str, audio: bytes,
) -> dict[str, Any]:
    item = twilio_voice._voice_state(tenant, call_id)
    call_lang = "en-US"
    if item:
        call_lang = str((item[1].get("state") or {}).get("call_language") or "en-US")
    transcript = transcribe_audio(audio, tenant=tenant, language=call_lang)
    result = run_turn(tenant, user, call_id=call_id, message=transcript)
    encoded_reply = result.get("speech_audio")
    if encoded_reply and local_voice.status().get("ready"):
        try:
            reply_audio = base64.b64decode(encoded_reply, validate=True)
            turn_count = local_voice.save_voice_test_recording(
                tenant, user, call_id=call_id,
                customer_audio=audio, agent_audio=reply_audio,
            )
            result["recording_saved"] = True
            result["recording_turn_count"] = turn_count
        except Exception:
            result["recording_saved"] = False
    else:
        result["recording_saved"] = True
    return {"transcript": transcript, **result}


def get_call_access(tenant: dict[str, Any], call_id: str) -> dict[str, Any] | None:
    try:
        with tenant_conn(tenant) as conn:
            row = conn.execute(
                "SELECT id, created_by, campaign_name, status, ended_at FROM calls WHERE id=%s",
                (call_id,),
            ).fetchone()
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "22P02":
            return None
        raise
    return dict(row) if row else None


def end_session(tenant: dict[str, Any], user: dict[str, Any], call_id: str) -> None:
    try:
        with tenant_conn(tenant) as conn:
            row = conn.execute(
                """UPDATE calls SET status='COMPLETED',ended_at=NOW(),updated_at=NOW()
                   WHERE id=%s AND created_by=%s AND campaign_name='AGENTOS_BROWSER_VOICE_TEST'
                   RETURNING brain_session_id""",
                (call_id, str(user["id"])),
            ).fetchone()
            if row and row.get("brain_session_id"):
                conn.execute(
                    """UPDATE brain_sessions SET status='ENDED',outcome_status='ENDED',
                       updated_at=NOW() WHERE id=%s""",
                    (row["brain_session_id"],),
                )
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "22P02":
            return None
        raise
