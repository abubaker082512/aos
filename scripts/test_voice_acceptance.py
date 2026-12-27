"""Independent black-box acceptance test suite for Voice-Test & VoiceBridge."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import io
import json
import math
from pathlib import Path
import re
import struct
import sys
import time
from types import ModuleType
import wave

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Local Windows Python may lack psycopg/openpyxl; stub only when absent so real
# packages (e.g., on Oracle VM) are used untouched.
try:
    import psycopg  # noqa: F401
except ImportError:
    _psycopg = ModuleType("psycopg")
    _psycopg_rows = ModuleType("psycopg.rows")
    _psycopg_rows.dict_row = object()
    _psycopg_sql = ModuleType("psycopg.sql")
    _psycopg.rows = _psycopg_rows
    _psycopg.sql = _psycopg_sql
    _psycopg.connect = lambda *a, **kw: None
    sys.modules["psycopg"] = _psycopg
    sys.modules["psycopg.rows"] = _psycopg_rows
    sys.modules["psycopg.sql"] = _psycopg_sql

try:
    import openpyxl  # noqa: F401
except ImportError:
    _openpyxl = ModuleType("openpyxl")
    _openpyxl.__path__ = []
    _openpyxl.Workbook = object
    _openpyxl.load_workbook = lambda *a, **kw: None
    _openpyxl_styles = ModuleType("openpyxl.styles")
    _openpyxl_styles.Alignment = object
    _openpyxl_styles.Font = object
    _openpyxl_styles.PatternFill = object
    _openpyxl_ws = ModuleType("openpyxl.worksheet")
    _openpyxl_ws.__path__ = []
    _openpyxl_dv = ModuleType("openpyxl.worksheet.datavalidation")
    _openpyxl_dv.DataValidation = object
    sys.modules["openpyxl"] = _openpyxl
    sys.modules["openpyxl.styles"] = _openpyxl_styles
    sys.modules["openpyxl.worksheet"] = _openpyxl_ws
    sys.modules["openpyxl.worksheet.datavalidation"] = _openpyxl_dv

from backend.brain import realtime_voice  # noqa: E402
from backend.brain.realtime_voice import (  # noqa: E402
    ContaboVoiceBridge,
    GeminiLiveBridge,
    create_voice_bridge,
)
from backend.tenant import routes as tenant_routes  # noqa: E402
from backend.tenant import voice_test_service  # noqa: E402


# ---------------------------------------------------------------------------
# Black-box helpers & synthetic audio / HTTP transport fixtures
# ---------------------------------------------------------------------------

_REAL_ASYNC_CLIENT = httpx.AsyncClient
CHUNK_42MS_BYTES = 1364  # ~42.67ms @ 16kHz signed PCM16 mono (matches ScriptProcessor(2048) @ 48kHz)


def pcm16_tone(ms: float, rms_target: float, freq: float = 440.0, sample_rate: int = 16000) -> bytes:
    n_samples = max(1, int(round(ms * sample_rate / 1000.0)))
    amp = min(32767.0, rms_target * math.sqrt(2.0) * 32768.0)
    samples = [
        int(max(-32768, min(32767, round(amp * math.sin(2.0 * math.pi * freq * i / sample_rate)))))
        for i in range(n_samples)
    ]
    return struct.pack(f"<{n_samples}h", *samples)


def pcm16_silence(ms: float, sample_rate: int = 16000) -> bytes:
    n_samples = max(1, int(round(ms * sample_rate / 1000.0)))
    return b"\x00\x00" * n_samples


def make_wav_bytes(ms: float = 500.0, sample_rate: int = 16000) -> bytes:
    pcm = pcm16_tone(ms, 0.08, sample_rate=sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def chunk_bytes(data: bytes, size: int) -> list[bytes]:
    return [data[i : i + size] for i in range(0, len(data), size)]


def make_tenant(slug: str = "apex", business_name: str = "Apex Realty") -> dict:
    return {
        "id": "11111111-1111-1111-1111-111111111111",
        "slug": slug,
        "business_name": business_name,
        "industry_code": "real_estate",
        "status": "ACTIVE",
        "database_status": "READY",
        "db_record_status": "READY",
        "database_password_cipher": "cipher",
    }


def make_user(user_id: str = "user-1", *, permissions: list[str] | None = None, status: str = "ACTIVE") -> dict:
    return {
        "id": user_id,
        "full_name": "Sara Khan",
        "email": "sara@example.com",
        "role": "AGENT",
        "role_code": "AGENT",
        "role_name": "Agent",
        "status": status,
        "permissions": permissions if permissions is not None else ["calls.view", "calls.manage"],
    }


def make_call_ctx(**overrides) -> dict:
    ctx = {
        "call_id": "call-acc-1",
        "brain_session_id": "sess-acc-1",
        "direction": "INBOUND",
        "language": "en-US",
        "customer_name": "Sara Khan",
        "customer_phone": "+971501234567",
        "customer_email": "sara@example.com",
        "public_base_url": "https://acceptance.test",
    }
    ctx.update(overrides)
    return ctx


class AcceptanceMockContaboTransport(httpx.AsyncBaseTransport):
    def __init__(
        self,
        *,
        stt_text: str = "Looking for a two bedroom apartment in Dubai Marina",
        ollama_reply: str = "I found a great two-bedroom apartment in Dubai Marina. Would you like to book a viewing?",
        tags_status: int = 200,
        stt_status: int = 200,
        ollama_status: int = 200,
        tts_delays: list[float] | None = None,
    ):
        self.stt_text = stt_text
        self.ollama_reply = ollama_reply
        self.tags_status = tags_status
        self.stt_status = stt_status
        self.ollama_status = ollama_status
        self.tts_delays = list(tts_delays or [])
        self.stt_calls: list[dict] = []
        self.chat_calls: list[dict] = []
        self.tts_calls: list[dict] = []
        self.tts_pcm = pcm16_tone(400, 0.2, sample_rate=24000)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/tags":
            if self.tags_status >= 400:
                return httpx.Response(self.tags_status, json={"error": "tags unavailable"})
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:1.5b-instruct-q4_K_M"}]})
        if path == "/voice-api/stt":
            self.stt_calls.append({
                "language": request.url.params.get("language"),
                "bytes": len(request.content),
            })
            if self.stt_status >= 400:
                return httpx.Response(self.stt_status, json={"error": "stt failure"})
            return httpx.Response(
                200,
                json={"text": self.stt_text, "language": request.url.params.get("language") or "en"},
            )
        if path == "/voice-api/tts":
            payload = json.loads(request.content.decode("utf-8"))
            self.tts_calls.append(payload)
            if self.tts_delays:
                delay = self.tts_delays.pop(0)
                if delay > 0:
                    await asyncio.sleep(delay)
            return httpx.Response(200, content=self.tts_pcm)
        if path == "/api/chat":
            payload = json.loads(request.content.decode("utf-8"))
            self.chat_calls.append(payload)
            if self.ollama_status >= 400:
                return httpx.Response(self.ollama_status, json={"error": "ollama error"})
            mid = max(1, len(self.ollama_reply) // 2)
            lines = [
                json.dumps({"message": {"content": self.ollama_reply[:mid]}}),
                json.dumps({"message": {"content": self.ollama_reply[mid:]}}),
            ]
            return httpx.Response(200, content=("\n".join(lines) + "\n").encode("utf-8"))
        return httpx.Response(404)


def build_acceptance_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="acceptance-test-secret")
    app.mount(
        "/static",
        StaticFiles(directory=str(ROOT_DIR / "backend" / "static")),
        name="static",
    )

    @app.post("/__test_session")
    async def set_sess(request: Request):
        body = await request.json()
        request.session.clear()
        for k, v in body.items():
            request.session[k] = v
        return {"ok": True}

    app.include_router(tenant_routes.router)
    return app


def ws_collect_until(ws, stop_fn, *, max_frames: int = 200) -> tuple[list[dict], list[bytes]]:
    events: list[dict] = []
    audio_frames: list[bytes] = []
    for _ in range(max_frames):
        msg = ws.receive()
        mtype = msg.get("type")
        if mtype == "websocket.close":
            break
        if msg.get("bytes") is not None:
            audio_frames.append(msg["bytes"])
        elif msg.get("text") is not None:
            ev = json.loads(msg["text"])
            events.append(ev)
            if stop_fn(ev, events, audio_frames):
                break
    return events, audio_frames


def patch_common_voice_deps(monkeypatch, *, provider: str = "ollama", transport=None, tenant=None, user=None):
    tenant = tenant or make_tenant()
    user = user or make_user()
    persisted: list[tuple[str, str]] = []
    tool_calls: list[tuple[str, dict]] = []

    monkeypatch.setattr(
        realtime_voice,
        "get_provider_config",
        lambda t, include_secret=False: {
            "provider": provider,
            "model": "qwen2.5:7b-instruct-q4_K_M" if provider == "ollama" else "gemini-2.5-flash",
            "endpoint": "http://127.0.0.1:11435/api/generate",
            "api_key": "test-gemini-key" if provider == "gemini" else None,
            "enabled": True,
        },
    )
    monkeypatch.setattr(realtime_voice, "_known_areas", lambda t: ["Dubai Marina", "Downtown Dubai"])
    monkeypatch.setattr(realtime_voice, "get_shared_guide", lambda: "Be concise and grounded.")
    monkeypatch.setattr(
        realtime_voice,
        "_persist_turn_message",
        lambda t, ctx, role, content: persisted.append((role, content)),
    )

    def _fake_tool(t, ctx, name, args):
        tool_calls.append((name, dict(args)))
        if name == "search_properties":
            ctx["last_property_id"] = "prop-101"
            ctx["last_property_ids"] = ["prop-101"]
            return {
                "matched_count": 1,
                "properties": [
                    {
                        "id": "prop-101",
                        "title": "Marina Gate 2BR",
                        "area": "Dubai Marina",
                        "bedrooms": 2,
                        "price_aed": 140000,
                    }
                ],
            }
        if name == "request_viewing":
            return {
                "saved": True,
                "schedule_link_url": "https://acceptance.test/t/apex/viewings/tok-1",
                "delivery_results": [{"channel": "whatsapp", "status": "QUEUED"}],
            }
        return {"found": False}

    monkeypatch.setattr(realtime_voice, "_execute_tool", _fake_tool)
    if transport is not None:
        monkeypatch.setattr(
            realtime_voice.httpx,
            "AsyncClient",
            lambda *a, **kw: _REAL_ASYNC_CLIENT(transport=transport, timeout=kw.get("timeout", 30.0)),
        )

    monkeypatch.setattr(tenant_routes.service, "get_tenant_by_slug", lambda s: tenant if s == tenant["slug"] else None)
    monkeypatch.setattr(
        tenant_routes.service,
        "ensure_workspace_ready",
        lambda t: t if t else (_ for _ in ()).throw(ValueError("Workspace not found.")),
    )
    monkeypatch.setattr(
        tenant_routes.service,
        "get_user",
        lambda t, uid: user if uid == user["id"] else None,
    )
    return tenant, user, persisted, tool_calls


# ---------------------------------------------------------------------------
# 1. Factory Routing & Fallback / Error Handling
# ---------------------------------------------------------------------------


def test_create_voice_bridge_factory_routing_and_error_fallbacks(monkeypatch):
    async def noop_audio(_b: bytes) -> None:
        return None

    async def noop_event(_e: dict) -> None:
        return None

    tenant = make_tenant()
    ctx = make_call_ctx()

    # Case-insensitive "ollama" routes to ContaboVoiceBridge
    for prov in ("ollama", "Ollama"):
        monkeypatch.setattr(
            realtime_voice,
            "get_provider_config",
            lambda t, p=prov: {"provider": p, "endpoint": "http://127.0.0.1:11435/api/generate", "enabled": True},
        )
        bridge = create_voice_bridge(tenant, ctx, on_audio=noop_audio, on_event=noop_event)
        assert isinstance(bridge, ContaboVoiceBridge)
        for method in ("connect", "trigger_greeting", "send_pcm16", "send_text", "interrupt", "set_client_speaking", "close"):
            assert callable(getattr(bridge, method))

    # "gemini" or fallback/non-ollama provider routes to GeminiLiveBridge
    for prov in ("gemini", "openai", ""):
        monkeypatch.setattr(
            realtime_voice,
            "get_provider_config",
            lambda t, p=prov: {"provider": p, "api_key": "k", "enabled": True},
        )
        bridge = create_voice_bridge(tenant, ctx, on_audio=noop_audio, on_event=noop_event)
        assert isinstance(bridge, GeminiLiveBridge)

    # GeminiLiveBridge missing API key raises cleanly
    async def _run_errors():
        monkeypatch.setattr(
            realtime_voice,
            "get_provider_config",
            lambda t, include_secret=False: {"provider": "gemini", "api_key": "", "enabled": True},
        )
        g_bridge = create_voice_bridge(tenant, ctx, on_audio=noop_audio, on_event=noop_event)
        with pytest.raises(ValueError, match="API key"):
            await g_bridge.connect()

        # ContaboVoiceBridge recovers when /api/tags returns 500, handles STT 500, and emits error on Ollama 500
        transport = AcceptanceMockContaboTransport(tags_status=500, stt_status=500, ollama_status=500)
        events: list[dict] = []

        async def rec_event(ev: dict) -> None:
            events.append(ev)

        patch_common_voice_deps(monkeypatch, provider="ollama", transport=transport)
        c_bridge = create_voice_bridge(tenant, ctx, on_audio=noop_audio, on_event=rec_event)
        await c_bridge.connect()
        assert any(ev.get("type") == "ready" and ev.get("provider") == "ollama" for ev in events)

        # Feed valid speech + 750ms silence -> STT 500 must not crash bridge
        for c in chunk_bytes(pcm16_tone(350, 0.06) + pcm16_silence(750), CHUNK_42MS_BYTES):
            await c_bridge.send_pcm16(c)
        for _ in range(50):
            if len(transport.stt_calls) >= 1:
                break
            await asyncio.sleep(0.02)
        assert len(transport.stt_calls) == 1

        # Text turn -> Ollama 500 emits structured error event cleanly
        await c_bridge.send_text("Show me apartments")
        for _ in range(50):
            if any(ev.get("type") == "error" for ev in events):
                break
            await asyncio.sleep(0.02)
        assert any(ev.get("type") == "error" for ev in events)
        await c_bridge.close()

    asyncio.run(_run_errors())


# ---------------------------------------------------------------------------
# 2. Full FastAPI WebSocket Black-Box Flow (42.67ms Mic PCM16)
# ---------------------------------------------------------------------------


def test_ws_full_voice_flow_42ms_chunks_pause_stt_llm_tts(monkeypatch):
    transport = AcceptanceMockContaboTransport(
        stt_text="I want a two bedroom apartment in Dubai Marina",
        ollama_reply="We have Marina Gate 2BR available. Shall I schedule a viewing?",
    )
    tenant, user, persisted, tool_calls = patch_common_voice_deps(monkeypatch, provider="ollama", transport=transport)
    call_row = {
        "id": "call-ws-1",
        "direction": "INBOUND",
        "customer_name": "Sara Khan",
        "customer_phone": "+971501234567",
        "status": "IN_PROGRESS",
        "brain_session_id": "sess-ws-1",
        "created_by": user["id"],
        "campaign_name": "AGENTOS_BROWSER_VOICE_TEST",
        "ended_at": None,
    }
    voice_state = {"state": {"call_language": "en-US", "customer_email": "sara@example.com"}}
    monkeypatch.setattr(
        tenant_routes.twilio_voice,
        "_voice_state",
        lambda t, cid: (dict(call_row), dict(voice_state)) if cid == "call-ws-1" else None,
    )

    app = build_acceptance_app()
    with TestClient(app) as client:
        client.post("/__test_session", json={"tenant_slug": "apex", "tenant_user_id": user["id"]})
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-ws-1") as ws:
            # 1. Greeting lifecycle: ready + ai_transcript + 24kHz binary audio + turn_complete
            greet_events, greet_audio = ws_collect_until(ws, lambda ev, *_: ev.get("type") == "turn_complete")
            assert greet_events[0] == {"type": "ready", "provider": "ollama", "mic_expected": True}
            assert any(ev.get("type") == "ai_transcript" and ev.get("text") for ev in greet_events)
            greet_pcm = b"".join(greet_audio)
            assert len(greet_pcm) > 0 and len(greet_pcm) % 2 == 0

            # Clear client playback state so VAD accepts normal speech immediately
            ws.send_json({"type": "playback", "speaking": False})

            # 2. Stream simulated 42.67ms mic PCM16 audio:
            #    400ms speech + 450ms mid-sentence pause + 400ms speech + 750ms trailing silence
            utterance = (
                pcm16_tone(400, 0.06)
                + pcm16_silence(450)
                + pcm16_tone(400, 0.06)
                + pcm16_silence(750)
            )
            for chunk in chunk_bytes(utterance, CHUNK_42MS_BYTES):
                ws.send_bytes(chunk)

            turn_events, turn_audio = ws_collect_until(ws, lambda ev, *_: ev.get("type") == "turn_complete")
            event_types = [ev.get("type") for ev in turn_events]

            assert len(transport.stt_calls) == 1
            assert transport.stt_calls[0]["language"] == "auto"
            assert "user_transcript" in event_types
            assert "ai_transcript" in event_types
            assert event_types[-1] == "turn_complete"

            user_tx = next(ev["text"] for ev in turn_events if ev.get("type") == "user_transcript")
            assert user_tx == "I want a two bedroom apartment in Dubai Marina"
            ai_tx = "".join(ev["text"] for ev in turn_events if ev.get("type") == "ai_transcript")
            assert "Marina Gate" in ai_tx

            reply_pcm = b"".join(turn_audio)
            assert len(reply_pcm) > 0 and len(reply_pcm) % 2 == 0
            assert any(name == "search_properties" for name, _ in tool_calls)
            assert ("CUSTOMER", user_tx) in persisted
            assert any(role == "ASSISTANT" and "Marina Gate" in msg for role, msg in persisted)


def test_ws_outbound_arabic_stt_hint_and_schedule_link_event(monkeypatch):
    transport = AcceptanceMockContaboTransport(
        stt_text="أريد حجز موعد معاينة غداً مساءً",
        ollama_reply="تم حجز موعد المعاينة وأرسلت لك رابط الجدول.",
    )
    tenant, user, _, tool_calls = patch_common_voice_deps(monkeypatch, provider="ollama", transport=transport)
    call_row = {
        "id": "call-ws-ar",
        "direction": "OUTBOUND",
        "customer_name": "Layla",
        "customer_phone": "+971509998888",
        "status": "IN_PROGRESS",
        "brain_session_id": "sess-ws-ar",
        "created_by": user["id"],
        "campaign_name": "AGENTOS_BROWSER_VOICE_TEST",
        "ended_at": None,
    }
    voice_state = {"state": {"call_language": "ar-AE", "last_property_ids": ["prop-101"]}}
    monkeypatch.setattr(
        tenant_routes.twilio_voice,
        "_voice_state",
        lambda t, cid: (dict(call_row), dict(voice_state)) if cid == "call-ws-ar" else None,
    )

    app = build_acceptance_app()
    with TestClient(app) as client:
        client.post("/__test_session", json={"tenant_slug": "apex", "tenant_user_id": user["id"]})
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-ws-ar") as ws:
            greet_events, _ = ws_collect_until(ws, lambda ev, *_: ev.get("type") == "turn_complete")
            greet_text = "".join(ev.get("text", "") for ev in greet_events if ev.get("type") == "ai_transcript")
            assert "مرحباً" in greet_text
            ws.send_json({"type": "playback", "speaking": False})

            # Send speech + 750ms silence in 42.67ms frames
            for chunk in chunk_bytes(pcm16_tone(400, 0.06) + pcm16_silence(750), CHUNK_42MS_BYTES):
                ws.send_bytes(chunk)

            turn_events, turn_audio = ws_collect_until(ws, lambda ev, *_: ev.get("type") == "turn_complete")
            assert transport.stt_calls[0]["language"] == "ar-AE"
            assert any(name == "request_viewing" for name, _ in tool_calls)
            assert any(
                ev.get("type") == "schedule_link" and ev.get("url") == "https://acceptance.test/t/apex/viewings/tok-1"
                for ev in turn_events
            )
            assert len(b"".join(turn_audio)) > 0


def test_ws_protocol_auth_ownership_lifecycle_and_resilience(monkeypatch):
    transport = AcceptanceMockContaboTransport()
    tenant, user, _, _ = patch_common_voice_deps(monkeypatch, provider="ollama", transport=transport)
    call_row = {
        "id": "call-ws-sec",
        "direction": "INBOUND",
        "customer_name": "Sara Khan",
        "customer_phone": "+971501234567",
        "status": "IN_PROGRESS",
        "brain_session_id": "sess-ws-sec",
        "created_by": user["id"],
        "campaign_name": "AGENTOS_BROWSER_VOICE_TEST",
        "ended_at": None,
    }
    voice_state = {"state": {"call_language": "en-US"}}
    monkeypatch.setattr(
        tenant_routes.twilio_voice,
        "_voice_state",
        lambda t, cid: (dict(call_row), dict(voice_state)) if cid == "call-ws-sec" else None,
    )

    app = build_acceptance_app()
    with TestClient(app) as client:
        # Missing session -> error + close
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-ws-sec") as ws:
            assert ws.receive_json()["type"] == "error"

        client.post("/__test_session", json={"tenant_slug": "apex", "tenant_user_id": user["id"]})

        # Unknown tenant -> error
        with client.websocket_connect("/t/unknown-co/api/voice-test/ws/call-ws-sec") as ws:
            assert ws.receive_json()["type"] == "error"

        # Missing calls.manage permission -> error
        user["permissions"] = ["calls.view"]
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-ws-sec") as ws:
            ev = ws.receive_json()
            assert ev["type"] == "error" and "calls.manage" in ev["message"]
        user["permissions"] = ["calls.view", "calls.manage"]

        # Wrong owner -> error
        call_row["created_by"] = "someone-else"
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-ws-sec") as ws:
            assert ws.receive_json()["type"] == "error"
        call_row["created_by"] = user["id"]

        # Ended call -> error
        call_row["status"] = "COMPLETED"
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-ws-sec") as ws:
            ev = ws.receive_json()
            assert ev["type"] == "error" and "ended" in ev["message"].lower()
        call_row["status"] = "IN_PROGRESS"

        # Active WS survives odd-byte PCM16, non-JSON text, and blank text turns
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-ws-sec") as ws:
            ws_collect_until(ws, lambda ev, *_: ev.get("type") == "turn_complete")
            ws.send_bytes(b"\x01\x02\x03")
            ws.send_text("{not-valid-json")
            ws.send_json({"type": "text", "text": "   "})
            ws.send_json({"type": "text", "text": "Hello there"})
            events, audio = ws_collect_until(ws, lambda ev, *_: ev.get("type") == "turn_complete")
            assert any(ev.get("type") == "user_transcript" and ev.get("text") == "Hello there" for ev in events)
            assert len(b"".join(audio)) > 0


# ---------------------------------------------------------------------------
# 3. Immediate Greeting Interrupt & Playback Control Protocol
# ---------------------------------------------------------------------------


def test_ws_immediate_interrupt_during_greeting_and_followup(monkeypatch):
    # First TTS call (greeting) delays 2.0s so we can interrupt mid-greeting via WS
    transport = AcceptanceMockContaboTransport(tts_delays=[2.0, 0.0])
    _, user, _, _ = patch_common_voice_deps(monkeypatch, provider="ollama", transport=transport)
    call_row = {
        "id": "call-ws-int",
        "direction": "INBOUND",
        "customer_name": "Sara Khan",
        "customer_phone": "+971501234567",
        "status": "IN_PROGRESS",
        "brain_session_id": "sess-ws-int",
        "created_by": user["id"],
        "campaign_name": "AGENTOS_BROWSER_VOICE_TEST",
        "ended_at": None,
    }
    monkeypatch.setattr(
        tenant_routes.twilio_voice,
        "_voice_state",
        lambda t, cid: (dict(call_row), {"state": {"call_language": "en-US"}}) if cid == "call-ws-int" else None,
    )

    app = build_acceptance_app()
    with TestClient(app) as client:
        client.post("/__test_session", json={"tenant_slug": "apex", "tenant_user_id": user["id"]})
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-ws-int") as ws:
            # Wait for ready + greeting ai_transcript (while greeting TTS is still sleeping)
            initial_events, initial_audio = ws_collect_until(
                ws, lambda ev, *_: ev.get("type") == "ai_transcript"
            )
            assert initial_events[0]["type"] == "ready"
            assert initial_audio == []

            t0 = time.monotonic()
            ws.send_json({"type": "interrupt"})
            int_events, _ = ws_collect_until(ws, lambda ev, *_: ev.get("type") == "interrupted")
            elapsed = time.monotonic() - t0
            assert elapsed < 1.0, f"Interrupt should cancel greeting immediately, took {elapsed:.2f}s"
            assert not any(ev.get("type") == "turn_complete" for ev in int_events)

            # Follow-up turn succeeds immediately after greeting interrupt
            ws.send_json({"type": "text", "text": "Show me apartments in Dubai Marina"})
            turn_events, turn_audio = ws_collect_until(ws, lambda ev, *_: ev.get("type") == "turn_complete")
            assert any(ev.get("type") == "user_transcript" for ev in turn_events)
            assert any(ev.get("type") == "ai_transcript" for ev in turn_events)
            assert len(b"".join(turn_audio)) > 0


def test_ws_playback_speaking_true_false_gates_vad(monkeypatch):
    transport = AcceptanceMockContaboTransport(stt_text="Yes please send details")
    _, user, _, _ = patch_common_voice_deps(monkeypatch, provider="ollama", transport=transport)
    call_row = {
        "id": "call-ws-pb",
        "direction": "INBOUND",
        "customer_name": "Sara Khan",
        "customer_phone": "+971501234567",
        "status": "IN_PROGRESS",
        "brain_session_id": "sess-ws-pb",
        "created_by": user["id"],
        "campaign_name": "AGENTOS_BROWSER_VOICE_TEST",
        "ended_at": None,
    }
    monkeypatch.setattr(
        tenant_routes.twilio_voice,
        "_voice_state",
        lambda t, cid: (dict(call_row), {"state": {"call_language": "en-US"}}) if cid == "call-ws-pb" else None,
    )

    app = build_acceptance_app()
    with TestClient(app) as client:
        client.post("/__test_session", json={"tenant_slug": "apex", "tenant_user_id": user["id"]})
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-ws-pb") as ws:
            ws_collect_until(ws, lambda ev, *_: ev.get("type") == "turn_complete")

            # Moderate audio (above speech_thresh ~0.0066, below barge_thresh ~0.025)
            moderate_speech = pcm16_tone(400, 0.015) + pcm16_silence(750)

            # While browser reports playback speaking=true, moderate speaker bleed must NOT call STT
            ws.send_json({"type": "playback", "speaking": True})
            for chunk in chunk_bytes(moderate_speech, CHUNK_42MS_BYTES):
                ws.send_bytes(chunk)

            # Send speaking=false -> immediately unlocks normal speech sensitivity
            ws.send_json({"type": "playback", "speaking": False})

            for chunk in chunk_bytes(moderate_speech, CHUNK_42MS_BYTES):
                ws.send_bytes(chunk)

            turn_events, turn_audio = ws_collect_until(ws, lambda ev, *_: ev.get("type") == "turn_complete")
            # Exactly 1 STT call (first batch during speaking=true was suppressed; second batch after speaking=false succeeded)
            assert len(transport.stt_calls) == 1
            assert any(ev.get("type") == "user_transcript" and ev.get("text") == "Yes please send details" for ev in turn_events)
            assert len(b"".join(turn_audio)) > 0


# ---------------------------------------------------------------------------
# 4. REST Voice-Test Endpoints Contract & Response Shapes
# ---------------------------------------------------------------------------


def test_rest_voice_test_endpoints_response_shapes_and_lifecycle(monkeypatch):
    tenant = make_tenant()
    user = make_user()
    db_state = {
        "calls": {},
        "sessions": {},
        "messages": [],
    }

    @contextmanager
    def fake_tenant_conn(_t):
        class _Cur:
            def __init__(self, row=None):
                self._row = row

            def fetchone(self):
                return self._row

        class _Conn:
            def execute(self, sql, params=()):
                s = " ".join(sql.split()).lower()
                if "to_regclass('public.leads')" in s:
                    return _Cur({"present": False})
                if s.startswith("insert into brain_sessions"):
                    sid = f"sess-{len(db_state['sessions']) + 1}"
                    db_state["sessions"][sid] = {
                        "id": sid,
                        "linked_lead_id": None,
                        "identity_json": json.loads(params[3]),
                        "status": "ACTIVE",
                    }
                    return _Cur({"id": sid})
                if s.startswith("insert into brain_messages"):
                    db_state["messages"].append(params)
                    return _Cur()
                if s.startswith("insert into calls"):
                    cid = f"call-{len(db_state['calls']) + 1}"
                    db_state["calls"][cid] = {
                        "id": cid,
                        "direction": params[0],
                        "customer_name": params[1],
                        "customer_phone": params[2],
                        "status": "IN_PROGRESS",
                        "created_by": params[4],
                        "campaign_name": "AGENTOS_BROWSER_VOICE_TEST",
                        "brain_session_id": params[5],
                        "voice_state": json.loads(params[6]),
                        "ended_at": None,
                    }
                    return _Cur({"id": cid})
                if "select created_by,campaign_name from calls" in s:
                    c = db_state["calls"].get(params[0])
                    return _Cur({"created_by": c["created_by"], "campaign_name": c["campaign_name"]} if c else None)
                if "select id, created_by, campaign_name, status, ended_at from calls" in s:
                    c = db_state["calls"].get(params[0])
                    return _Cur(
                        {
                            "id": c["id"],
                            "created_by": c["created_by"],
                            "campaign_name": c["campaign_name"],
                            "status": c["status"],
                            "ended_at": c["ended_at"],
                        }
                        if c
                        else None
                    )
                if "select linked_lead_id,identity_json from brain_sessions" in s:
                    sess = db_state["sessions"].get(params[0])
                    return _Cur(sess)
                if s.startswith("update calls set status='completed'"):
                    c = db_state["calls"].get(params[0])
                    if c and str(c["created_by"]) == str(params[1]):
                        c["status"] = "COMPLETED"
                        c["ended_at"] = "now"
                        return _Cur({"brain_session_id": c["brain_session_id"]})
                    return _Cur(None)
                if s.startswith("update brain_sessions set status='ended'"):
                    sess = db_state["sessions"].get(params[0])
                    if sess:
                        sess["status"] = "ENDED"
                    return _Cur()
                return _Cur()

        yield _Conn()

    monkeypatch.setattr(tenant_routes.service, "get_tenant_by_slug", lambda s: tenant if s == "apex" else None)
    monkeypatch.setattr(tenant_routes.service, "ensure_workspace_ready", lambda t: t)
    monkeypatch.setattr(tenant_routes.service, "get_user", lambda t, uid: user if uid == user["id"] else None)
    monkeypatch.setattr(voice_test_service, "tenant_conn", fake_tenant_conn)
    monkeypatch.setattr(
        voice_test_service,
        "get_provider_config",
        lambda t, include_secret=False: {
            "provider": "ollama",
            "model": "qwen2.5:7b-instruct-q4_K_M",
            "endpoint": "http://127.0.0.1:11435/api/generate",
            "enabled": True,
        },
    )
    monkeypatch.setattr(
        voice_test_service.twilio_voice,
        "_voice_state",
        lambda t, cid: (dict(db_state["calls"][cid]), dict(db_state["calls"][cid]["voice_state"])) if cid in db_state["calls"] else None,
    )
    monkeypatch.setattr(voice_test_service.twilio_voice, "begin_voice_turn", lambda t, cid, txt: cid in db_state["calls"])
    monkeypatch.setattr(
        voice_test_service.twilio_voice,
        "save_turn",
        lambda t, cid, *, user_text, brain_reply, state: db_state["calls"][cid]["voice_state"].update({"state": state}),
    )
    monkeypatch.setattr(
        voice_test_service.agent_runtime,
        "run_turn",
        lambda **kw: {"brain_reply": f"Echo: {kw['customer_message']}", "state": kw["current_state"]},
    )
    monkeypatch.setattr(voice_test_service.local_voice, "status", lambda: {"ready": True, "message": "Local voice ready"})
    monkeypatch.setattr(voice_test_service.local_voice, "transcribe", lambda audio: "Spoken test inquiry")
    monkeypatch.setattr(voice_test_service.local_voice, "synthesize", lambda text: b"RIFFfakewav")
    monkeypatch.setattr(
        voice_test_service.local_voice,
        "save_voice_test_recording",
        lambda *a, **kw: 1,
    )

    app = build_acceptance_app()
    with TestClient(app) as client:
        # Unauthenticated checks
        page_anon = client.get("/t/apex/voice-test", follow_redirects=False)
        assert page_anon.status_code == 302
        assert page_anon.headers["location"] == "/t/apex/login"
        assert client.post("/t/apex/api/voice-test/sessions", json={}).status_code == 401

        client.post("/__test_session", json={"tenant_slug": "apex", "tenant_user_id": user["id"]})

        # Missing consent -> 400
        bad = client.post(
            "/t/apex/api/voice-test/sessions",
            json={"customer_name": "Sara", "consent_to_recording": False},
        )
        assert bad.status_code == 400

        # Start session -> required response shape
        started = client.post(
            "/t/apex/api/voice-test/sessions",
            json={
                "customer_name": "Sara Khan",
                "customer_phone": "+971501234567",
                "customer_email": "sara@example.com",
                "consent_to_recording": True,
                "direction": "OUTBOUND",
                "language": "en-US",
            },
        )
        assert started.status_code == 200
        s_data = started.json()
        for key in (
            "ok",
            "call_id",
            "session_id",
            "direction",
            "language",
            "opening_greeting",
            "customer_name",
            "customer_phone",
            "customer_email",
        ):
            assert key in s_data
        assert s_data["ok"] is True
        assert s_data["direction"] == "OUTBOUND"
        call_id = s_data["call_id"]

        # Text turn -> required response shape
        assert client.post(f"/t/apex/api/voice-test/sessions/{call_id}/turn", json={"message": "   "}).status_code == 400
        turn_resp = client.post(
            f"/t/apex/api/voice-test/sessions/{call_id}/turn",
            json={"message": "2BR in Dubai Marina"},
        )
        assert turn_resp.status_code == 200
        t_data = turn_resp.json()
        assert set(t_data.keys()) >= {"reply", "call_id", "speech_audio", "speech_audio_mime"}
        assert t_data["call_id"] == call_id
        assert t_data["reply"] == "Echo: 2BR in Dubai Marina"
        assert t_data["speech_audio_mime"] == "audio/wav"

        # Audio turn -> required response shape
        audio_resp = client.post(
            f"/t/apex/api/voice-test/sessions/{call_id}/audio-turn",
            files={"audio": ("mic.wav", make_wav_bytes(), "audio/wav")},
        )
        assert audio_resp.status_code == 200
        a_data = audio_resp.json()
        assert a_data["transcript"] == "Spoken test inquiry"
        assert a_data["reply"] == "Echo: Spoken test inquiry"
        assert a_data["call_id"] == call_id
        assert a_data["speech_audio_mime"] == "audio/wav"

        # End session -> {"ok": True}, and prevents subsequent WS reconnect
        end_resp = client.post(f"/t/apex/api/voice-test/sessions/{call_id}/end")
        assert end_resp.status_code == 200
        assert end_resp.json() == {"ok": True}

        with client.websocket_connect(f"/t/apex/api/voice-test/ws/{call_id}") as ws:
            ev = ws.receive_json()
            assert ev["type"] == "error" and "ended" in ev["message"].lower()


# ---------------------------------------------------------------------------
# 5. Frontend HTML/JS Contract Check via HTTP
# ---------------------------------------------------------------------------


def test_voice_test_html_and_served_js_contracts(monkeypatch):
    tenant, user, _, _ = patch_common_voice_deps(monkeypatch, provider="ollama")
    monkeypatch.setattr(
        voice_test_service,
        "get_provider_config",
        lambda t, include_secret=False: {
            "provider": "ollama",
            "model": "qwen2.5:7b-instruct-q4_K_M",
            "endpoint": "http://127.0.0.1:11435/api/generate",
            "enabled": True,
        },
    )

    app = build_acceptance_app()
    with TestClient(app) as client:
        client.post("/__test_session", json={"tenant_slug": "apex", "tenant_user_id": user["id"]})
        page = client.get("/t/apex/voice-test")
        assert page.status_code == 200
        html = page.text

        for dom_id in (
            "voiceStart",
            "voiceListen",
            "voiceStop",
            "voiceDirection",
            "voiceLanguage",
            "voiceLiveHandsFree",
            "voiceTranscriptConsent",
            "voiceTextForm",
            "voiceTextInput",
            "voiceStatus",
            "voiceSessionState",
            "voiceTranscript",
        ):
            assert f'id="{dom_id}"' in html, f"Rendered HTML missing id={dom_id}"

        assert "Real-Time Gemini Live Voice" not in html
        assert "powered by Gemini Live Native Audio" not in html

        m = re.search(r'src="(/static/js/tenant_voice_test\.js\?v=([A-Za-z0-9_-]+))"', html)
        assert m, "Missing versioned tenant_voice_test.js script tag"
        assert m.group(2) != "20261223-contabo-label1", "JS cache-buster must be updated"

        js_resp = client.get(m.group(1))
        assert js_resp.status_code == 200
        js_text = js_resp.text
        assert "innerHTML" not in js_text
        assert "type: 'interrupt'" in js_text or 'type: "interrupt"' in js_text
        assert "type: 'playback'" in js_text or 'type: "playback"' in js_text


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
