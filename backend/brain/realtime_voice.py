from __future__ import annotations

import asyncio
import base64
from contextlib import suppress
from difflib import SequenceMatcher
import json
import logging
import math
import re
import struct
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit
import httpx
import websockets

from backend.brain.channels import website_handoff, website_inventory
from backend.brain.provider_config import get_provider_config
from backend.brain.shared_guide import get_shared_guide
from backend.tenant import delivery_service
from backend.tenant.service import tenant_conn

logger = logging.getLogger(__name__)

LIVE_MODEL = "models/gemini-2.5-flash-native-audio-preview-09-2025"
LIVE_WS_BASE = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"

# ---- Pure-Python G.711 mu-law <-> Linear PCM16 (compatible with Python 3.12-3.14+) ----
_MULAW_DECODE = [0] * 256
for _i in range(256):
    _v = ~_i & 0xFF
    _sign = -1 if (_v & 0x80) else 1
    _exp = (_v >> 4) & 0x07
    _mant = _v & 0x0F
    _sample = ((_mant << 3) + 0x84) << _exp
    _MULAW_DECODE[_i] = _sign * (_sample - 0x84)


def _encode_mulaw_sample(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0
    if sample < 0:
        sample = -sample
    if sample > 32635:
        sample = 32635
    sample += 0x84
    exp = 7
    mask = 0x4000
    while exp > 0 and not (sample & mask):
        exp -= 1
        mask >>= 1
    mant = (sample >> (exp + 3)) & 0x0F
    return (~(sign | (exp << 4) | mant)) & 0xFF


def mulaw8k_to_pcm16_16k(mulaw_bytes: bytes) -> bytes:
    """Decode 8kHz G.711 mu-law bytes and upsample 2x to 16kHz signed PCM16."""
    if not mulaw_bytes:
        return b""
    samples_8k = [_MULAW_DECODE[b] for b in mulaw_bytes]
    out: list[int] = []
    n = len(samples_8k)
    for i, s0 in enumerate(samples_8k):
        s1 = samples_8k[i + 1] if i + 1 < n else s0
        out.append(s0)
        out.append((s0 + s1) >> 1)
    return struct.pack(f"<{len(out)}h", *out)


def pcm16_24k_to_mulaw8k(pcm_bytes: bytes) -> bytes:
    """Downsample 24kHz signed PCM16 3x to 8kHz and encode to G.711 mu-law."""
    n_samples = len(pcm_bytes) // 2
    if n_samples < 3:
        return b""
    samples = struct.unpack(f"<{n_samples}h", pcm_bytes[: n_samples * 2])
    out = bytearray()
    for i in range(0, n_samples - 2, 3):
        avg = (samples[i] + samples[i + 1] + samples[i + 2]) // 3
        out.append(_encode_mulaw_sample(avg))
    return bytes(out)


def _known_areas(tenant: dict[str, Any]) -> list[str]:
    try:
        with tenant_conn(tenant) as conn:
            rows = conn.execute(
                "SELECT DISTINCT area FROM properties WHERE status='ACTIVE' AND area IS NOT NULL AND area <> ''"
            ).fetchall()
        return [str(r["area"]).strip() for r in rows if str(r.get("area") or "").strip()]
    except Exception:
        return []


def _snap_area(tenant: dict[str, Any], raw_area: str | None) -> str:
    area = str(raw_area or "").strip()
    if not area:
        return ""
    known = _known_areas(tenant)
    if not known:
        return area
    low_map = {a.lower(): a for a in known}
    if area.lower() in low_map:
        return low_map[area.lower()]
    if area.lower() == "marina" and "dubai marina" in low_map:
        return low_map["dubai marina"]
    best, ratio = area, 0.0
    for a in known:
        r = SequenceMatcher(None, area.lower(), a.lower()).ratio()
        if r > ratio:
            ratio = r
            best = a
    return best if ratio >= 0.78 else area


def _tool_declarations() -> list[dict[str, Any]]:
    return [
        {
            "functionDeclarations": [
                {
                    "name": "search_properties",
                    "description": (
                        "Search the tenant's live real estate inventory in PostgreSQL. "
                        "Call this whenever the customer gives enough criteria (purpose RENT or SALE, area, bedrooms, budget_max) "
                        "or asks what properties are available."
                    ),
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "purpose": {"type": "STRING", "description": "RENT or SALE"},
                            "area": {"type": "STRING", "description": "Area/community such as Dubai Marina, Business Bay, Downtown Dubai, JVC"},
                            "bedrooms": {"type": "INTEGER", "description": "Number of bedrooms (0 for studio)"},
                            "budget_max": {"type": "NUMBER", "description": "Maximum budget as full AED amount (e.g. 140000 for 140k, 2000000 for 2M)"},
                            "property_type": {"type": "STRING", "description": "Optional: apartment, villa, townhouse, penthouse"},
                        },
                        "required": ["purpose"],
                    },
                },
                {
                    "name": "get_property_details",
                    "description": "Fetch verified full details (price, size, bedrooms, community, furnishing) for a specific property by ID, reference number, or title.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "query": {"type": "STRING", "description": "Property ID, reference number, or title/tower name"},
                        },
                        "required": ["query"],
                    },
                },
                {
                    "name": "create_or_link_lead",
                    "description": "Save or update the caller's contact details (name, phone, email, notes) in the CRM.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "full_name": {"type": "STRING"},
                            "phone": {"type": "STRING"},
                            "email": {"type": "STRING"},
                            "notes": {"type": "STRING"},
                        },
                    },
                },
                {
                    "name": "request_viewing",
                    "description": (
                        "Schedule viewing requests for one or MULTIPLE properties the caller asked to see, "
                        "create a shareable viewing schedule link, and optionally send it to their WhatsApp or Email."
                    ),
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "property_ids": {
                                "type": "ARRAY",
                                "items": {"type": "STRING"},
                                "description": "List of property UUIDs from search_properties or get_property_details",
                            },
                            "property_id": {"type": "STRING", "description": "Single property UUID if scheduling just one"},
                            "preferred_time_text": {"type": "STRING", "description": "Customer's preferred day/time, e.g. 'tomorrow afternoon'"},
                            "send_via": {"type": "STRING", "description": "Optional delivery channel: 'whatsapp', 'email', or 'both'"},
                            "phone": {"type": "STRING", "description": "Customer phone/WhatsApp number if provided"},
                            "email": {"type": "STRING", "description": "Customer email address if provided"},
                        },
                    },
                },
            ]
        }
    ]


def _execute_tool(
    tenant: dict[str, Any],
    call_ctx: dict[str, Any],
    name: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    """Run a grounded tenant-scoped tool synchronously (called via asyncio.to_thread)."""
    try:
        if name == "search_properties":
            purpose = str(args.get("purpose") or "").upper()
            if purpose not in {"RENT", "SALE"}:
                purpose = "RENT"
            area = _snap_area(tenant, args.get("area"))
            state: dict[str, Any] = {"purpose": purpose}
            if area:
                state["area"] = area
            if args.get("bedrooms") is not None:
                state["bedrooms"] = int(args["bedrooms"])
            if args.get("budget_max") is not None:
                state["budget_max"] = float(args["budget_max"])
            if args.get("property_type"):
                state["property_type"] = str(args["property_type"]).strip()

            res = website_inventory.search_inventory(tenant, state, limit=5)
            items = res.get("properties") or []
            compact = [
                {
                    "id": str(it.get("id")),
                    "reference": it.get("reference_number"),
                    "title": it.get("title"),
                    "purpose": it.get("purpose"),
                    "area": it.get("area"),
                    "community": it.get("community"),
                    "building": it.get("building"),
                    "bedrooms": it.get("bedrooms"),
                    "price_aed": it.get("price"),
                    "furnishing": it.get("furnishing"),
                    "size": f"{it.get('size')} {it.get('size_unit') or 'sqft'}" if it.get("size") else None,
                }
                for it in items
            ]
            if compact:
                call_ctx["last_property_id"] = compact[0]["id"]
                call_ctx["last_property_ids"] = [c["id"] for c in compact]
            return {
                "matched_count": len(compact),
                "searched_area": area or "Any",
                "available_areas": _known_areas(tenant),
                "properties": compact,
            }

        if name == "get_property_details":
            q = str(args.get("query") or "").strip()
            with tenant_conn(tenant) as conn:
                row = conn.execute(
                    """
                    SELECT id, reference_number, title, purpose, property_type, area, community, building,
                           bedrooms, bathrooms, price, furnishing, size, size_unit, description
                    FROM properties
                    WHERE status='ACTIVE' AND (
                        id::text = %s OR LOWER(reference_number) = LOWER(%s)
                        OR title ILIKE %s OR building ILIKE %s OR area ILIKE %s
                    )
                    ORDER BY updated_at DESC LIMIT 1
                    """,
                    (q, q, f"%{q}%", f"%{q}%", f"%{q}%"),
                ).fetchone()
            if not row:
                return {"found": False, "message": "No active property matched that query."}
            call_ctx["last_property_id"] = str(row["id"])
            return {"found": True, "property": dict(row)}

        if name == "create_or_link_lead":
            full_name = str(args.get("full_name") or call_ctx.get("customer_name") or "Voice Caller").strip()[:180]
            phone = str(args.get("phone") or call_ctx.get("customer_phone") or "").strip()[:60] or None
            email = str(args.get("email") or call_ctx.get("customer_email") or "").strip()[:220] or None
            notes = str(args.get("notes") or "").strip()[:1000] or None
            with tenant_conn(tenant) as conn:
                lead = None
                if phone or email:
                    lead = conn.execute(
                        """SELECT id, full_name, phone, email FROM leads WHERE status='ACTIVE' AND (
                           (%s <> '' AND regexp_replace(COALESCE(phone,''),'[^0-9]','','g')=regexp_replace(%s,'[^0-9]','','g')) OR
                           (%s <> '' AND LOWER(COALESCE(email,''))=LOWER(%s)))
                           ORDER BY updated_at DESC LIMIT 1""",
                        (phone or "", phone or "", email or "", email or ""),
                    ).fetchone()
                if lead:
                    lead_id = str(lead["id"])
                    conn.execute(
                        "UPDATE leads SET full_name=COALESCE(%s,full_name), phone=COALESCE(%s,phone), email=COALESCE(%s,email), notes=COALESCE(%s,notes), updated_at=NOW() WHERE id=%s",
                        (full_name, phone, email, notes, lead_id),
                    )
                else:
                    row = conn.execute(
                        "INSERT INTO leads(full_name, phone, email, notes, status) VALUES(%s, %s, %s, %s, 'ACTIVE') RETURNING id",
                        (full_name, phone, email, notes),
                    ).fetchone()
                    lead_id = str(row["id"])
                if call_ctx.get("brain_session_id"):
                    conn.execute(
                        "UPDATE brain_sessions SET linked_lead_id=%s, updated_at=NOW() WHERE id=%s",
                        (lead_id, call_ctx["brain_session_id"]),
                    )
            call_ctx["linked_lead_id"] = lead_id
            return {"saved": True, "lead_id": lead_id}

        if name == "request_viewing":
            raw_ids = args.get("property_ids") or []
            if isinstance(raw_ids, str):
                raw_ids = [raw_ids]
            prop_ids = [str(p).strip() for p in raw_ids if str(p or "").strip()]
            single_id = str(args.get("property_id") or "").strip()
            if single_id and single_id not in prop_ids:
                prop_ids.append(single_id)
            if not prop_ids:
                if call_ctx.get("last_property_ids"):
                    prop_ids = list(call_ctx["last_property_ids"])
                elif call_ctx.get("last_property_id"):
                    prop_ids = [str(call_ctx["last_property_id"])]

            pref_time = str(args.get("preferred_time_text") or "").strip() or None
            send_via = str(args.get("send_via") or "").strip().lower()
            phone = str(args.get("phone") or call_ctx.get("customer_phone") or "").strip() or None
            email = str(args.get("email") or call_ctx.get("customer_email") or "").strip() or None

            if phone or email:
                _execute_tool(tenant, call_ctx, "create_or_link_lead", {"phone": phone, "email": email})
            lead_id = call_ctx.get("linked_lead_id")
            if not lead_id:
                res = _execute_tool(tenant, call_ctx, "create_or_link_lead", {})
                lead_id = res.get("lead_id")
            if not prop_ids:
                return {"saved": False, "error": "Please identify which property or properties the customer wants to view first."}

            link_info = delivery_service.create_viewing_schedule_link(
                tenant,
                lead_id=lead_id,
                property_ids=prop_ids,
                preferred_time=pref_time,
                customer_name=call_ctx.get("customer_name"),
                customer_phone=phone,
                customer_email=email,
                delivery_channel=send_via or None,
                base_url=call_ctx.get("public_base_url"),
            )
            call_ctx["last_schedule_link"] = link_info["url"]

            delivery_results = []
            if send_via in {"whatsapp", "email", "both"}:
                delivery_results = delivery_service.send_schedule_link(
                    tenant,
                    token=link_info["token"],
                    link_url=link_info["url"],
                    customer_name=str(call_ctx.get("customer_name") or ""),
                    properties=link_info["properties"],
                    preferred_time=pref_time,
                    channel=send_via,
                    phone=phone,
                    email=email,
                )

            return {
                "saved": True,
                "scheduled_count": len(link_info["request_ids"]),
                "request_ids": link_info["request_ids"],
                "schedule_link_url": link_info["url"],
                "delivery_results": delivery_results,
                "status": "PENDING_TEAM_CONFIRMATION",
                "note": "Viewing request(s) saved as pending team confirmation. Share the schedule_link_url or confirm delivery status honestly.",
            }
    except Exception as exc:
        logger.exception("Realtime tool execution failed: %s", name)
        return {"error": str(exc)}
    return {"error": f"Unknown tool: {name}"}


def _build_system_instruction(tenant: dict[str, Any], call_ctx: dict[str, Any]) -> str:
    guide = get_shared_guide()
    biz = str(tenant.get("business_name") or "Apex Realty")
    direction = str(call_ctx.get("direction") or "INBOUND").upper()
    cust_name = str(call_ctx.get("customer_name") or "Customer")
    areas = ", ".join(_known_areas(tenant)) or "Dubai Marina, Business Bay, Downtown Dubai, JVC"
    return (
        f"You are the warm, natural, human-sounding real estate voice assistant for {biz}.\n"
        f"CALL DIRECTION: {direction}. CALLER NAME: {cust_name}.\n"
        f"AVAILABLE INVENTORY AREAS: {areas}.\n\n"
        "LIVE PHONE CALL RULES:\n"
        "- Speak naturally like a real human consultant in 1 to 2 short sentences per turn. Never read bullet points, markdown, or asterisks aloud.\n"
        "- LANGUAGE MIRRORING: Automatically detect and reply in the exact language the caller speaks (English, Arabic / العربية, or Urdu / اردو). If they switch languages mid-call, switch immediately.\n"
        "- INTERRUPTIONS: If the caller interrupts you mid-sentence, stop naturally and address what they just said.\n"
        "- GROUNDING & TOOL CALLING: NEVER invent properties, prices, or availability, and NEVER say 'Let me check' or 'One moment' without calling the tool! Whenever the caller asks about properties or gives search criteria, IMMEDIATELY invoke `search_properties` (or `get_property_details`) FIRST before speaking any filler.\n"
        "- VOICE MEDIA RULE: Never say 'Here are the photos' on a voice call. Offer to send photos on WhatsApp or schedule a viewing.\n"
        "- VIEWINGS & SCHEDULE LINKS: When the caller wants to schedule one or multiple properties, call `request_viewing` with all requested `property_ids` (and `send_via` if they asked for WhatsApp or Email). After calling `request_viewing`, tell them it is pending team confirmation and offer to send the viewing schedule link to their WhatsApp or email (only claim it was sent if `delivery_results` shows status SENT).\n\n"
        f"SHARED AGENT GUIDE:\n{guide[:2800]}"
    )


def _persist_turn_message(tenant: dict[str, Any], call_ctx: dict[str, Any], role: str, content: str) -> None:
    text = str(content or "").strip()
    if not text:
        return
    try:
        with tenant_conn(tenant) as conn:
            sid = call_ctx.get("brain_session_id")
            if sid:
                conn.execute(
                    "INSERT INTO brain_messages(session_id, role, content) VALUES(%s, %s, %s)",
                    (sid, role, text[:5000]),
                )
                conn.execute(
                    "UPDATE brain_sessions SET last_message_at=NOW(), updated_at=NOW() WHERE id=%s",
                    (sid,),
                )
            cid = call_ctx.get("call_id")
            if cid:
                prefix = "Caller" if role == "CUSTOMER" else "AgentOS"
                line = f"{prefix}: {text[:1000]}"
                conn.execute(
                    """UPDATE calls SET
                       transcript_text = CASE WHEN COALESCE(transcript_text,'')='' THEN %s ELSE transcript_text || E'\n' || %s END,
                       updated_at=NOW()
                       WHERE id=%s""",
                    (line, line, cid),
                )
    except Exception:
        logger.exception("Failed to persist realtime voice message")


class GeminiLiveBridge:
    """Async bidirectional bridge between Browser/Twilio WebSocket and Gemini Multimodal Live API."""

    def __init__(
        self,
        tenant: dict[str, Any],
        call_ctx: dict[str, Any],
        *,
        on_audio: Callable[[bytes], Awaitable[None]],
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
    ):
        self.tenant = tenant
        self.call_ctx = call_ctx
        self.on_audio = on_audio
        self.on_event = on_event
        self.ws = None
        self._closed = False
        self._recv_task: asyncio.Task | None = None
        self._user_buf: list[str] = []
        self._ai_buf: list[str] = []

    async def connect(self) -> None:
        cfg = await asyncio.to_thread(get_provider_config, self.tenant, include_secret=True)
        api_key = str(cfg.get("api_key") or "").strip()
        if not api_key:
            raise ValueError("Gemini API key is required for Live Voice. Save your Gemini key in AI Brain settings.")
        sys_instruction = await asyncio.to_thread(_build_system_instruction, self.tenant, self.call_ctx)
        url = f"{LIVE_WS_BASE}?key={api_key}"
        self.ws = await websockets.connect(url, max_size=8 * 1024 * 1024, open_timeout=12)

        try:
            setup_msg = {
                "setup": {
                    "model": LIVE_MODEL,
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {
                            "voiceConfig": {
                                "prebuiltVoiceConfig": {"voiceName": "Aoede"}
                            }
                        },
                    },
                    "inputAudioTranscription": {},
                    "outputAudioTranscription": {},
                    "systemInstruction": {
                        "parts": [{"text": sys_instruction}]
                    },
                    "tools": _tool_declarations(),
                }
            }
            await self.ws.send(json.dumps(setup_msg))
            raw = await asyncio.wait_for(self.ws.recv(), timeout=10)
            ack = json.loads(raw)
            if "setupComplete" not in ack:
                raise RuntimeError(f"Unexpected Gemini Live setup response: {raw[:200]}")
        except Exception:
            try:
                await self.ws.close()
            except Exception:
                pass
            self.ws = None
            raise

        self._recv_task = asyncio.create_task(self._receive_loop())
        await self.on_event({"type": "ready", "provider": "gemini", "mic_expected": True})

    async def trigger_greeting(self) -> None:
        direction = str(self.call_ctx.get("direction") or "INBOUND").upper()
        name = str(self.call_ctx.get("customer_name") or "").strip()
        lang = str(self.call_ctx.get("language") or "en-US").lower()
        lang_hint = "Arabic" if lang.startswith("ar") else ("Urdu" if lang.startswith("ur") else "English")
        if direction == "OUTBOUND":
            prompt = (
                f"Start the outbound phone call now in {lang_hint}. "
                f"Greet {name or 'the customer'} warmly by name, introduce yourself as the AI real estate assistant from "
                f"{self.tenant.get('business_name')}, and ask if now is a good time for a quick minute regarding their property enquiry."
            )
        else:
            prompt = (
                f"Answer the inbound phone call now in {lang_hint}. "
                f"Greet the caller warmly on behalf of {self.tenant.get('business_name')} and ask how you can help them today."
            )
        await self.send_text(prompt)

    async def send_pcm16(self, pcm_bytes: bytes) -> None:
        if self._closed or not self.ws or not pcm_bytes:
            return
        even_len = (len(pcm_bytes) // 2) * 2
        if even_len <= 0:
            return
        pcm = pcm_bytes[:even_len]
        msg = {
            "realtimeInput": {
                "mediaChunks": [
                    {
                        "mimeType": "audio/pcm;rate=16000",
                        "data": base64.b64encode(pcm).decode("ascii"),
                    }
                ]
            }
        }
        try:
            await self.ws.send(json.dumps(msg))
        except websockets.ConnectionClosed:
            pass

    async def send_text(self, text: str) -> None:
        if self._closed or not self.ws or not str(text or "").strip():
            return
        msg = {
            "clientContent": {
                "turns": [{"role": "user", "parts": [{"text": str(text).strip()}]}],
                "turnComplete": True,
            }
        }
        try:
            await self.ws.send(json.dumps(msg))
        except websockets.ConnectionClosed:
            pass

    async def interrupt(self) -> None:
        if self._closed:
            return
        await self._flush_transcripts()
        await self.on_event({"type": "interrupted"})

    def set_client_speaking(self, speaking: bool) -> None:
        return None

    async def _flush_transcripts(self) -> None:
        u_txt = "".join(self._user_buf).strip()
        a_txt = "".join(self._ai_buf).strip()
        self._user_buf.clear()
        self._ai_buf.clear()
        if u_txt:
            await asyncio.to_thread(_persist_turn_message, self.tenant, self.call_ctx, "CUSTOMER", u_txt)
        if a_txt:
            await asyncio.to_thread(_persist_turn_message, self.tenant, self.call_ctx, "ASSISTANT", a_txt)

    async def _receive_loop(self) -> None:
        try:
            async for raw in self.ws:
                if self._closed:
                    break
                data = json.loads(raw)

                # 1. Handle Gemini Live function calls against live PostgreSQL
                if "toolCall" in data:
                    calls = (data["toolCall"] or {}).get("functionCalls") or []
                    responses = []
                    for fc in calls:
                        fn_name = fc.get("name") or ""
                        fn_args = fc.get("args") or {}
                        fn_id = fc.get("id") or ""
                        await self.on_event({"type": "tool_call", "name": fn_name, "args": fn_args})
                        result = await asyncio.to_thread(_execute_tool, self.tenant, self.call_ctx, fn_name, fn_args)
                        if fn_name == "request_viewing" and isinstance(result, dict) and result.get("schedule_link_url"):
                            await self.on_event({
                                "type": "schedule_link",
                                "url": result["schedule_link_url"],
                                "delivery": result.get("delivery_results") or [],
                            })
                        responses.append({
                            "id": fn_id,
                            "name": fn_name,
                            "response": {"result": json.loads(json.dumps(result, default=str))},
                        })
                    if self._closed or not self.ws:
                        break
                    try:
                        await self.ws.send(json.dumps({"toolResponse": {"functionResponses": responses}}))
                    except websockets.ConnectionClosed:
                        break
                    continue

                # 2. Handle serverContent (audio chunks, transcripts, barge-in interruption, turnComplete)
                sc = data.get("serverContent") or {}
                if sc.get("interrupted"):
                    await self._flush_transcripts()
                    await self.on_event({"type": "interrupted"})

                in_tx = (sc.get("inputTranscription") or {}).get("text")
                if in_tx:
                    self._user_buf.append(in_tx)
                    await self.on_event({"type": "user_transcript", "text": in_tx})

                out_tx = (sc.get("outputTranscription") or {}).get("text")
                if out_tx:
                    self._ai_buf.append(out_tx)
                    await self.on_event({"type": "ai_transcript", "text": out_tx})

                mt = sc.get("modelTurn") or {}
                for part in mt.get("parts") or []:
                    inline = part.get("inlineData") or {}
                    mime = str(inline.get("mimeType") or "")
                    if mime.startswith("audio/pcm") and inline.get("data"):
                        await self.on_audio(base64.b64decode(inline["data"]))

                if sc.get("turnComplete"):
                    await self._flush_transcripts()
                    await self.on_event({"type": "turn_complete"})
        except websockets.ConnectionClosed:
            if not self._closed:
                self._closed = True
                try:
                    await self._flush_transcripts()
                except Exception:
                    logger.exception("Failed to flush Gemini transcripts after unexpected close")
                with suppress(Exception):
                    await self.on_event({"type": "error", "message": "Live voice connection closed unexpectedly."})
                if self.ws:
                    with suppress(Exception):
                        await self.ws.close()
                    self.ws = None
        except Exception as exc:
            logger.exception("GeminiLiveBridge receive loop error")
            try:
                await self.on_event({"type": "error", "message": str(exc)})
            except Exception:
                pass

    async def close(self) -> None:
        self._closed = True
        if self._recv_task:
            self._recv_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self._recv_task
            self._recv_task = None
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
            self.ws = None
        try:
            await self._flush_transcripts()
        except Exception:
            pass


def _ollama_tools_schema() -> list[dict[str, Any]]:
    raw = _tool_declarations()
    out: list[dict[str, Any]] = []
    for block in raw:
        for fn in block.get("functionDeclarations") or []:
            out.append({
                "type": "function",
                "function": {
                    "name": fn["name"],
                    "description": fn.get("description", ""),
                    "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
                },
            })
    return out


def _rms_pcm16(pcm: bytes) -> float:
    n = len(pcm) // 2
    if n <= 0:
        return 0.0
    samples = struct.unpack(f"<{n}h", pcm[: n * 2])
    sq = sum(s * s for s in samples)
    return math.sqrt(sq / n) / 32768.0


class ContaboVoiceBridge:
    """100% self-hosted real-time voice bridge: Contabo faster-whisper STT + streaming Qwen2.5 + Kokoro/Piper TTS."""

    BYTES_PER_MS = 32  # 16kHz signed PCM16 mono = 32,000 bytes/sec
    PREROLL_MAX_BYTES = 9600  # 300ms
    MIN_SPEECH_MS = 160.0  # >= 5,120 active speech bytes
    MIN_UTTERANCE_BYTES = 9600  # 300ms total utterance
    SILENCE_HANGOVER_MS = 700.0  # 22,400 bytes continuous silence
    MAX_UTTERANCE_BYTES = 480000  # 15,000ms cap
    BARGE_IN_MS = 250.0

    def __init__(
        self,
        tenant: dict[str, Any],
        call_ctx: dict[str, Any],
        *,
        on_audio: Callable[[bytes], Awaitable[None]],
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
    ):
        self.tenant = tenant
        self.call_ctx = call_ctx
        self.on_audio = on_audio
        self.on_event = on_event
        self._closed = False
        self._base_url = "http://127.0.0.1:11434"
        self._model = "qwen2.5:3b-instruct-q4_K_M"
        self._http: httpx.AsyncClient | None = None
        self._history: list[dict[str, Any]] = []
        self._turn_task: asyncio.Task | None = None
        self._ai_speaking = False
        self._playback_until = 0.0
        self._client_playback_deadline = 0.0
        self._pending_utterance: bytes | None = None

        # Byte/millisecond-based VAD state for 16kHz PCM16 mono
        self._pcm_remainder = b""
        self._preroll = bytearray()
        self._speech_buf = bytearray()
        self._barge_buf = bytearray()
        self._in_speech = False
        self._speech_ms = 0.0
        self._silence_ms = 0.0
        self._barge_ms = 0.0
        self._noise_floor = 0.003

    def _is_playback_active(self) -> bool:
        try:
            now = asyncio.get_running_loop().time()
        except RuntimeError:
            now = 0.0
        return self._ai_speaking or now < max(self._playback_until, self._client_playback_deadline)

    def set_client_speaking(self, speaking: bool) -> None:
        try:
            now = asyncio.get_running_loop().time()
        except RuntimeError:
            return
        if speaking:
            self._client_playback_deadline = min(now + 15.0, max(now + 2.0, self._playback_until + 2.0))
        else:
            self._client_playback_deadline = 0.0
            self._playback_until = 0.0

    async def connect(self) -> None:
        cfg = await asyncio.to_thread(get_provider_config, self.tenant, include_secret=True)
        endpoint = str(cfg.get("endpoint") or "http://127.0.0.1:11434/api/generate").strip()
        p = urlsplit(endpoint)
        self._base_url = f"{p.scheme}://{p.netloc}"
        configured_model = str(cfg.get("model") or "qwen2.5:7b-instruct-q4_K_M").strip()
        self._model = configured_model

        self._http = httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=10.0))
        # Prefer qwen2.5:1.5b-instruct-q4_K_M for near-instant CPU voice turns, then 3b
        try:
            tags = await self._http.get(f"{self._base_url}/api/tags")
            if tags.status_code == 200:
                names = [m.get("name", "") for m in (tags.json().get("models") or [])]
                if "qwen2.5:1.5b-instruct-q4_K_M" in names:
                    self._model = "qwen2.5:1.5b-instruct-q4_K_M"
                elif "qwen2.5:3b-instruct-q4_K_M" in names:
                    self._model = "qwen2.5:3b-instruct-q4_K_M"
        except Exception:
            pass

        biz = self.tenant.get("business_name") or "Apex Realty"
        known_areas = await asyncio.to_thread(_known_areas, self.tenant)
        areas = ", ".join(known_areas[:10]) or "Dubai Marina, Downtown Dubai, Palm Jumeirah"
        guide = (get_shared_guide() or "").strip()
        guide_excerpt = re.sub(r"\s+", " ", guide)[:700]
        direction = str(self.call_ctx.get("direction") or "INBOUND").upper()
        cust_name = str(self.call_ctx.get("customer_name") or "Customer").strip() or "Customer"
        lang = str(self.call_ctx.get("language") or "en-US").strip() or "en-US"
        sys_prompt = (
            f"You are the warm, natural human real estate voice advisor for {biz} in Dubai.\n"
            f"CALL DIRECTION: {direction}. CALLER NAME: {cust_name}. SESSION LANGUAGE: {lang}.\n"
            f"ACTIVE AREAS: {areas}.\n"
            f"AI BRAIN GUIDE: {guide_excerpt}\n"
            "RULES: Reply in the caller's language (English, Arabic, or Urdu). "
            "Keep spoken replies brief (1-2 natural sentences, plain text only, no markdown or bullets). "
            "Only state property names, prices, bedrooms, and sizes from [CRM_DATA] when provided; never invent listings."
        )
        self._history = [{"role": "system", "content": sys_prompt}]
        await self.on_event({"type": "ready", "provider": "ollama", "mic_expected": True})

    async def _speak_sentence(self, text: str) -> None:
        clean = re.sub(r"[*_`#]+", "", (text or "")).strip()
        if not clean or self._closed or not self._http:
            return
        resp = await self._http.post(
            f"{self._base_url}/voice-api/tts",
            json={"text": clean, "language": self.call_ctx.get("language", "en-US"), "voice": "af_heart"},
        )
        if resp.status_code != 200 or not resp.content:
            return
        pcm_len = (len(resp.content) // 2) * 2
        if pcm_len <= 0:
            return
        pcm = resp.content[:pcm_len]
        loop = asyncio.get_running_loop()
        for i in range(0, len(pcm), 4096):
            if self._closed:
                break
            chunk = pcm[i : i + 4096]
            self._playback_until = max(loop.time(), self._playback_until) + len(chunk) / 48000.0
            await self.on_audio(chunk)

    async def trigger_greeting(self) -> None:
        if self._closed:
            return
        direction = str(self.call_ctx.get("direction") or "INBOUND").upper()
        name = str(self.call_ctx.get("customer_name") or "").strip()
        first = name.split(" ")[0] if name else ""
        lang = str(self.call_ctx.get("language") or "en-US").lower()
        biz = self.tenant.get("business_name") or "Apex Realty"
        if lang.startswith("ar"):
            if direction == "OUTBOUND":
                greeting = f"مرحباً {first or 'بك'}، معك المساعد العقاري الذكي من {biz} بخصوص استفسارك العقاري. هل الوقت مناسب الآن للحديث لدقيقة؟"
            else:
                greeting = f"أهلاً بك في {biz}. كيف يمكنني مساعدتك اليوم؟"
        elif lang.startswith("ur"):
            if direction == "OUTBOUND":
                greeting = f"السلام علیکم {first or 'جناب'}، میں {biz} کا اے آئی پراپرٹی اسسٹنٹ بول رہا ہوں۔ کیا ابھی آپ کے پاس بات کرنے کے لیے ایک منٹ ہے؟"
            else:
                greeting = f"السلام علیکم! {biz} میں خوش آمدید۔ میں آپ کا اے آئی پراپرٹی اسسٹنٹ ہوں، بتائیے میں آپ کی کیا مدد کر سکتا ہوں؟"
        else:
            if direction == "OUTBOUND":
                who = f" {first}" if first and first.lower() not in {"apex", "owner"} else ""
                greeting = f"Hello{who}, this is the AI real estate assistant calling from {biz} regarding your property enquiry. Is now a good time to chat for a quick minute?"
            else:
                greeting = f"Hello! Thank you for calling {biz}. How can I help you today?"

        await self._cancel_active_turn(clear_pending=True)
        if self._closed:
            return
        self._history.append({"role": "assistant", "content": greeting})
        await self.on_event({"type": "ai_transcript", "text": greeting})
        if self._closed:
            return

        async def _greet_turn() -> None:
            self._ai_speaking = True
            cancelled = False
            try:
                await self._speak_sentence(greeting)
                if not self._closed:
                    await self.on_event({"type": "turn_complete"})
            except asyncio.CancelledError:
                cancelled = True
                raise
            except Exception as exc:
                logger.exception("ContaboVoiceBridge greeting error")
                if not self._closed:
                    with suppress(Exception):
                        await self.on_event({"type": "error", "message": str(exc)})
            finally:
                self._ai_speaking = False
                if self._turn_task is asyncio.current_task():
                    self._turn_task = None
                if not cancelled and not self._closed:
                    await self._drain_pending_utterances()

        self._turn_task = asyncio.create_task(_greet_turn())
        with suppress(asyncio.CancelledError):
            await self._turn_task

    async def _cancel_active_turn(self, *, clear_pending: bool = True) -> None:
        if clear_pending:
            self._pending_utterance = None
        current = asyncio.current_task()
        if self._turn_task and not self._turn_task.done() and self._turn_task is not current:
            self._turn_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self._turn_task
        if self._turn_task is not current:
            self._turn_task = None
        self._ai_speaking = False
        self._playback_until = 0.0
        self._client_playback_deadline = 0.0

    async def interrupt(self) -> None:
        if self._closed:
            return
        await self._cancel_active_turn(clear_pending=True)
        if self._closed:
            return
        await self.on_event({"type": "interrupted"})

    async def _drain_pending_utterances(self) -> None:
        while not self._closed and self._pending_utterance is not None:
            nxt = self._pending_utterance
            self._pending_utterance = None
            await self._handle_audio_utterance(nxt)

    async def _run_utterance_worker(self, utterance: bytes) -> None:
        try:
            if not self._closed:
                await self._handle_audio_utterance(utterance)
                await self._drain_pending_utterances()
        finally:
            if self._turn_task is asyncio.current_task():
                self._turn_task = None

    async def _finalize_utterance(self) -> None:
        utterance = bytes(self._speech_buf)
        speech_ms = self._speech_ms
        playback_active = self._is_playback_active()
        self._in_speech = False
        self._speech_buf.clear()
        self._preroll.clear()
        self._barge_buf.clear()
        self._speech_ms = 0.0
        self._silence_ms = 0.0
        self._barge_ms = 0.0

        if self._closed:
            return
        if speech_ms < self.MIN_SPEECH_MS or len(utterance) < self.MIN_UTTERANCE_BYTES:
            return
        if playback_active:
            return
        if self._turn_task and not self._turn_task.done():
            self._pending_utterance = utterance
            return
        self._turn_task = asyncio.create_task(self._run_utterance_worker(utterance))

    async def send_pcm16(self, pcm_bytes: bytes) -> None:
        if self._closed or not pcm_bytes:
            return
        data = self._pcm_remainder + pcm_bytes
        usable_len = (len(data) // 2) * 2
        self._pcm_remainder = data[usable_len:]
        pcm = data[:usable_len]
        if not pcm:
            return

        rms = _rms_pcm16(pcm)
        chunk_ms = len(pcm) / self.BYTES_PER_MS
        speech_thresh = max(0.0045, min(0.015, self._noise_floor * 2.2))
        barge_thresh = max(0.025, self._noise_floor * 4.5)
        playback_active = self._is_playback_active()

        if playback_active:
            if rms > barge_thresh:
                self._barge_ms += chunk_ms
                self._barge_buf.extend(pcm)
                if self._barge_ms >= self.BARGE_IN_MS:
                    promoted = bytes(self._barge_buf)
                    promoted_ms = self._barge_ms
                    self._barge_ms = 0.0
                    self._barge_buf.clear()
                    await self._cancel_active_turn(clear_pending=True)
                    if self._closed:
                        return
                    await self.on_event({"type": "interrupted"})
                    if self._closed:
                        return
                    self._in_speech = True
                    self._speech_buf = bytearray(self._preroll)
                    self._speech_buf.extend(promoted)
                    self._speech_ms = promoted_ms
                    self._silence_ms = 0.0
            else:
                self._barge_ms = 0.0
                self._barge_buf.clear()
            return

        self._barge_ms = 0.0
        self._barge_buf.clear()

        if rms > speech_thresh:
            self._silence_ms = 0.0
            self._speech_ms += chunk_ms
            if not self._in_speech:
                self._in_speech = True
                self._speech_buf = bytearray(self._preroll)
            self._speech_buf.extend(pcm)
        else:
            if not self._in_speech:
                self._noise_floor = max(0.001, min(0.008, self._noise_floor * 0.9 + rms * 0.1))
            self._preroll.extend(pcm)
            if len(self._preroll) > self.PREROLL_MAX_BYTES:
                excess = len(self._preroll) - self.PREROLL_MAX_BYTES
                if excess % 2:
                    excess += 1
                del self._preroll[:excess]
            if self._in_speech:
                self._speech_buf.extend(pcm)
                self._silence_ms += chunk_ms
                if self._silence_ms >= self.SILENCE_HANGOVER_MS:
                    await self._finalize_utterance()

        if self._in_speech and len(self._speech_buf) >= self.MAX_UTTERANCE_BYTES:
            await self._finalize_utterance()

    async def _handle_audio_utterance(self, pcm_bytes: bytes) -> None:
        if self._closed or not self._http:
            return
        try:
            raw_lang = str(self.call_ctx.get("language") or "").strip()
            stt_lang = "auto" if (not raw_lang or raw_lang.lower() in {"en", "en-us", "auto"}) else raw_lang
            resp = await self._http.post(
                f"{self._base_url}/voice-api/stt",
                params={"language": stt_lang},
                content=pcm_bytes,
                headers={"Content-Type": "application/octet-stream"},
            )
            resp.raise_for_status()
            text = str((resp.json() or {}).get("text") or "").strip()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Contabo STT error: %s", exc)
            return
        if not text:
            return
        await self.on_event({"type": "user_transcript", "text": text})
        await asyncio.to_thread(_persist_turn_message, self.tenant, self.call_ctx, "CUSTOMER", text)
        self._history.append({"role": "user", "content": text})
        await self._run_llm_and_tts()

    async def send_text(self, text: str) -> None:
        clean = (text or "").strip()
        if not clean or self._closed:
            return
        await self._cancel_active_turn(clear_pending=True)
        if self._closed:
            return
        await self.on_event({"type": "user_transcript", "text": clean})
        if self._closed:
            return
        await asyncio.to_thread(_persist_turn_message, self.tenant, self.call_ctx, "CUSTOMER", clean)
        if self._closed:
            return
        self._history.append({"role": "user", "content": clean})

        async def _text_turn() -> None:
            try:
                if not self._closed:
                    await self._run_llm_and_tts()
                    await self._drain_pending_utterances()
            finally:
                if self._turn_task is asyncio.current_task():
                    self._turn_task = None

        self._turn_task = asyncio.create_task(_text_turn())

    async def _run_llm_and_tts(self) -> None:
        if not self._http or self._closed:
            return
        tts_queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def _tts_worker() -> None:
            while True:
                sent = await tts_queue.get()
                try:
                    if sent is None:
                        return
                    self._ai_speaking = True
                    await self._speak_sentence(sent)
                finally:
                    self._ai_speaking = False
                    tts_queue.task_done()

        tts_task = asyncio.create_task(_tts_worker())
        try:
            # Fast 1-pass CRM pre-lookup so CPU LLM doesn't spend 20s on 2-pass tool schema eval
            last_user = next((m["content"] for m in reversed(self._history) if m["role"] == "user"), "")
            low = last_user.lower()
            crm_context = ""
            viewing_kws = (
                "book", "schedule", "viewing", "visit", "send link", "whatsapp", "email",
                "حجز", "موعد", "معاينة", "زيارة", "واتساب", "ايميل", "إيميل",
                "بک", "بکنگ", "وزٹ", "دیکھنا", "ملاقات", "واٹس ایپ", "ای میل",
            )
            detail_kws = (
                "detail", "size", "sqft", "more about", "tell me about",
                "تفاصيل", "مساحة", "معلومات", "تفصیل", "سائز",
            )
            search_kws = (
                "apartment", "villa", "penthouse", "studio", "bedroom", "bed", "rent", "buy", "sale",
                "property", "properties", "available", "listing", "marina", "downtown", "palm", "jvc",
                "hills", "price", "aed",
                "شقة", "شقق", "فيلا", "فلل", "استوديو", "غرف", "غرفة", "غرفتين", "ايجار", "إيجار",
                "للايجار", "للإيجار", "شراء", "بيع", "للبيع", "عقار", "عقارات", "متاح", "سعر",
                "درهم", "مارينا", "داون تاون",
                "فلیٹ", "اپارٹمنٹ", "ولا", "اسٹوڈیو", "کمرے", "بیڈروم", "کرایہ", "خریدنا",
                "فروخت", "پراپرٹی", "قیمت", "درہم",
            )
            if any(k in low for k in viewing_kws):
                await self.on_event({"type": "tool_call", "name": "request_viewing"})
                prop_ids = self.call_ctx.get("last_property_ids") or (
                    [self.call_ctx["last_property_id"]] if self.call_ctx.get("last_property_id") else []
                )
                res = await asyncio.to_thread(
                    _execute_tool,
                    self.tenant,
                    self.call_ctx,
                    "request_viewing",
                    {
                        "property_ids": prop_ids,
                        "preferred_time_text": last_user[:200],
                    },
                )
                surl = res.get("schedule_link_url") or res.get("schedule_url") or ""
                if surl:
                    await self.on_event({
                        "type": "schedule_link",
                        "url": surl,
                        "delivery": res.get("delivery_results") or [],
                    })
                    crm_context = f"\n[CRM_DATA: Viewing scheduled. Share link: {surl}]"
                elif res.get("error"):
                    crm_context = f"\n[CRM_DATA: {res['error']}]"
            elif any(k in low for k in detail_kws) and self.call_ctx.get("last_property_id"):
                await self.on_event({"type": "tool_call", "name": "get_property_details"})
                res = await asyncio.to_thread(
                    _execute_tool,
                    self.tenant,
                    self.call_ctx,
                    "get_property_details",
                    {"query": self.call_ctx["last_property_id"]},
                )
                if res.get("found") and res.get("property"):
                    pr = res["property"]
                    crm_context = (
                        f"\n[CRM_DATA: {pr.get('title')} in {pr.get('area')}, {pr.get('bedrooms')}BR, "
                        f"AED {pr.get('price')}, size {pr.get('size')} {pr.get('size_unit')}, {pr.get('furnishing')}]"
                    )
            elif any(k in low for k in search_kws):
                await self.on_event({"type": "tool_call", "name": "search_properties"})
                args: dict[str, Any] = {}
                if any(w in low for w in ("rent", "lease", "ايجار", "إيجار", "للايجار", "للإيجار", "کرایہ")):
                    args["purpose"] = "RENT"
                elif any(w in low for w in ("buy", "sale", "purchase", "شراء", "بيع", "للبيع", "خریدنا", "فروخت")):
                    args["purpose"] = "SALE"
                norm_low = low.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
                m_bed = re.search(r"(\d)\s*(?:bed|br|bhk|bedroom|غرف|غرفة|کمرے|بیڈ)", norm_low)
                if m_bed:
                    args["bedrooms"] = int(m_bed.group(1))
                elif any(w in low for w in ("studio", "استوديو", "اسٹوڈیو")):
                    args["bedrooms"] = 0
                known_areas = await asyncio.to_thread(_known_areas, self.tenant)
                for area_name in known_areas:
                    if area_name.lower() in low or any(w in low for w in area_name.lower().split() if len(w) >= 4):
                        args["area"] = area_name
                        break
                res = await asyncio.to_thread(_execute_tool, self.tenant, self.call_ctx, "search_properties", args)
                props = (res.get("properties") or [])[:3]
                if props:
                    summary = "; ".join(
                        f"{p.get('title')} in {p.get('area')} ({p.get('bedrooms')}BR, AED {p.get('price_aed')})"
                        for p in props
                    )
                    crm_context = f"\n[CRM_DATA: {summary}]"
                else:
                    crm_context = "\n[CRM_DATA: No exact match; ask about another area or budget.]"

            msgs = [self._history[0]] + self._history[1:][-6:]
            if crm_context and msgs and msgs[-1]["role"] == "user":
                msgs[-1] = {**msgs[-1], "content": msgs[-1]["content"] + crm_context}

            payload = {
                "model": self._model,
                "messages": msgs,
                "stream": True,
                "keep_alive": -1,
                "options": {"temperature": 0.35, "num_predict": 90, "num_ctx": 1024},
            }
            sentence_buf = ""
            full_reply = ""
            first_clause_sent = False

            async with self._http.stream("POST", f"{self._base_url}/api/chat", json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or self._closed:
                        continue
                    chunk = json.loads(line)
                    tok = str((chunk.get("message") or {}).get("content") or "")
                    if tok:
                        full_reply += tok
                        sentence_buf += tok
                        await self.on_event({"type": "ai_transcript", "text": tok})
                        delims = (", ", "; ", ": ", ". ", "? ", "! ", "؟ ", "۔ ", "\n") if not first_clause_sent else (". ", "? ", "! ", "؟ ", "۔ ", "\n")
                        if any(p in sentence_buf for p in delims) and len(sentence_buf.strip()) >= 14:
                            pat = r"^(.+?[,;:.?!؟۔\n])(?:\s+|$)(.*)$" if not first_clause_sent else r"^(.+?[.?!؟۔\n])(?:\s+|$)(.*)$"
                            m = re.search(pat, sentence_buf, re.S)
                            if m:
                                to_speak = m.group(1).strip()
                                sentence_buf = m.group(2)
                                first_clause_sent = True
                                await tts_queue.put(to_speak)

            if sentence_buf.strip():
                await tts_queue.put(sentence_buf.strip())
            if full_reply.strip():
                self._history.append({"role": "assistant", "content": full_reply.strip()})
                await asyncio.to_thread(_persist_turn_message, self.tenant, self.call_ctx, "ASSISTANT", full_reply.strip())

            await tts_queue.put(None)
            await tts_task
            await self.on_event({"type": "turn_complete"})
        except asyncio.CancelledError:
            if not tts_task.done():
                tts_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await tts_task
            raise
        except Exception as exc:
            if not tts_task.done():
                tts_task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await tts_task
            logger.exception("ContaboVoiceBridge turn error")
            if not self._closed:
                with suppress(Exception):
                    await self.on_event({"type": "error", "message": str(exc)})
        finally:
            if not tts_task.done():
                tts_task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await tts_task
            self._ai_speaking = False

    async def close(self) -> None:
        self._closed = True
        self._pending_utterance = None
        await self._cancel_active_turn(clear_pending=True)
        self._preroll.clear()
        self._speech_buf.clear()
        self._barge_buf.clear()
        if self._http:
            try:
                await self._http.aclose()
            except Exception:
                pass
            self._http = None


def create_voice_bridge(
    tenant: dict[str, Any],
    call_ctx: dict[str, Any],
    *,
    on_audio: Callable[[bytes], Awaitable[None]],
    on_event: Callable[[dict[str, Any]], Awaitable[None]],
):
    cfg = get_provider_config(tenant)
    if str(cfg.get("provider") or "").strip().lower() == "ollama":
        return ContaboVoiceBridge(tenant, call_ctx, on_audio=on_audio, on_event=on_event)
    return GeminiLiveBridge(tenant, call_ctx, on_audio=on_audio, on_event=on_event)
