"""M1 Automated Unit & Integration Tests for VoiceBridge & WebSocket Routes."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import json
import math
from pathlib import Path
import struct
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Local Windows Python may lack psycopg/openpyxl/etc.; stub missing modules before importing backend modules.
try:
    import psycopg  # noqa: F401
except ImportError:
    _psycopg = ModuleType("psycopg")
    _psycopg_rows = ModuleType("psycopg.rows")
    _psycopg_rows.dict_row = object()
    _psycopg.rows = _psycopg_rows
    _psycopg.connect = lambda *a, **kw: None
    sys.modules["psycopg"] = _psycopg
    sys.modules["psycopg.rows"] = _psycopg_rows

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
    _rms_pcm16,
    create_voice_bridge,
)
from backend.tenant import routes as tenant_routes  # noqa: E402
from backend.tenant import voice_test_service  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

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


def chunk_bytes(data: bytes, chunk_size: int) -> list[bytes]:
    return [data[i : i + chunk_size] for i in range(0, len(data), chunk_size)]


def make_tenant(business_name: str = "Apex Realty") -> dict:
    return {
        "id": "11111111-1111-1111-1111-111111111111",
        "slug": "apex",
        "business_name": business_name,
        "industry_code": "real_estate",
        "status": "ACTIVE",
        "database_status": "READY",
        "db_record_status": "READY",
        "database_password_cipher": "cipher",
    }


def make_call_ctx(**overrides) -> dict:
    ctx = {
        "call_id": "22222222-2222-2222-2222-222222222222",
        "brain_session_id": "33333333-3333-3333-3333-333333333333",
        "direction": "INBOUND",
        "language": "en-US",
        "customer_name": "Sara Khan",
        "customer_phone": "+971501234567",
        "customer_email": "sara@example.com",
        "public_base_url": "https://example.test",
    }
    ctx.update(overrides)
    return ctx


_REAL_ASYNC_CLIENT = httpx.AsyncClient


class MockContaboTransport(httpx.AsyncBaseTransport):
    def __init__(self, *, stt_text: str = "Two bedroom apartment in Dubai Marina", ollama_status: int = 200, ollama_reply: str = "I found two great apartments in Dubai Marina.", chat_delay: float = 0.0):
        self.stt_calls: list[dict] = []
        self.tts_calls: list[dict] = []
        self.chat_calls: list[dict] = []
        self.stt_text = stt_text
        self.ollama_status = ollama_status
        self.ollama_reply = ollama_reply
        self.stt_delay = 0.0
        self.chat_delay = chat_delay
        self.tts_pcm = pcm16_tone(1200, 0.2, sample_rate=24000)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:1.5b-instruct-q4_K_M"}]})
        if path == "/voice-api/stt":
            if self.stt_delay:
                await asyncio.sleep(self.stt_delay)
            self.stt_calls.append({
                "language": request.url.params.get("language"),
                "bytes": len(request.content),
            })
            return httpx.Response(200, json={"text": self.stt_text, "language": request.url.params.get("language") or "en"})
        if path == "/voice-api/tts":
            payload = json.loads(request.content.decode("utf-8"))
            self.tts_calls.append(payload)
            return httpx.Response(200, content=self.tts_pcm)
        if path == "/api/chat":
            payload = json.loads(request.content.decode("utf-8"))
            self.chat_calls.append(payload)
            if self.ollama_status >= 400:
                return httpx.Response(self.ollama_status, json={"error": "Ollama server failure"})
            if self.chat_delay:
                await asyncio.sleep(self.chat_delay)
            lines = [
                json.dumps({"message": {"content": self.ollama_reply[:24]}}),
                json.dumps({"message": {"content": self.ollama_reply[24:]}}),
            ]
            body = ("\n".join(lines) + "\n").encode("utf-8")
            return httpx.Response(200, content=body)
        return httpx.Response(404)


def patch_bridge_deps(monkeypatch, *, provider: str = "ollama", areas=None, tool_results=None):
    persisted: list[tuple[str, str]] = []
    tool_calls: list[tuple[str, dict]] = []
    areas = areas if areas is not None else ["Dubai Marina", "Downtown Dubai", "Business Bay"]
    tool_results = tool_results if tool_results is not None else {}

    monkeypatch.setattr(
        realtime_voice,
        "get_provider_config",
        lambda tenant, include_secret=False: {
            "provider": provider,
            "model": "qwen2.5:7b-instruct-q4_K_M" if provider == "ollama" else "gemini-2.5-flash",
            "endpoint": "http://127.0.0.1:11435/api/generate",
            "api_key": "test-gemini-key" if provider == "gemini" else None,
            "enabled": True,
        },
    )
    monkeypatch.setattr(realtime_voice, "_known_areas", lambda tenant: list(areas))
    monkeypatch.setattr(realtime_voice, "get_shared_guide", lambda: "Be helpful, concise, and grounded.")
    monkeypatch.setattr(
        realtime_voice,
        "_persist_turn_message",
        lambda tenant, ctx, role, content: persisted.append((role, content)),
    )

    def _fake_exec(tenant, ctx, name, args):
        tool_calls.append((name, dict(args)))
        if name in tool_results:
            res = tool_results[name]
            return res(args) if callable(res) else res
        if name == "search_properties":
            ctx["last_property_id"] = "prop-1"
            ctx["last_property_ids"] = ["prop-1"]
            return {
                "matched_count": 1,
                "properties": [
                    {"id": "prop-1", "title": "Marina Gate 2BR", "area": "Dubai Marina", "bedrooms": 2, "price_aed": 140000}
                ],
            }
        if name == "request_viewing":
            return {"saved": True, "schedule_link_url": "https://example.test/v/tok123", "delivery_results": []}
        if name == "get_property_details":
            return {"found": True, "property": {"title": "Marina Gate 2BR", "area": "Dubai Marina", "bedrooms": 2, "price": 140000, "size": 1200, "size_unit": "sqft", "furnishing": "FURNISHED"}}
        return {}

    monkeypatch.setattr(realtime_voice, "_execute_tool", _fake_exec)
    return persisted, tool_calls


async def connect_mock_bridge(monkeypatch, transport: MockContaboTransport, **ctx_overrides):
    events: list[dict] = []
    audio_chunks: list[bytes] = []

    async def on_audio(pcm: bytes) -> None:
        audio_chunks.append(pcm)

    async def on_event(ev: dict) -> None:
        events.append(ev)

    bridge = ContaboVoiceBridge(make_tenant(), make_call_ctx(**ctx_overrides), on_audio=on_audio, on_event=on_event)
    monkeypatch.setattr(
        realtime_voice.httpx,
        "AsyncClient",
        lambda *a, **kw: _REAL_ASYNC_CLIENT(transport=transport, timeout=kw.get("timeout", 30.0)),
    )
    await bridge.connect()
    return bridge, events, audio_chunks


# ---------------------------------------------------------------------------
# 1. ContaboVoiceBridge VAD & Turn Serialization Tests
# ---------------------------------------------------------------------------

def test_short_click_does_not_call_stt_or_cancel_turn(monkeypatch):
    async def _run():
        patch_bridge_deps(monkeypatch)
        transport = MockContaboTransport()
        bridge, events, _ = await connect_mock_bridge(monkeypatch, transport)

        gate = asyncio.Event()
        cancelled = False

        async def slow_turn():
            nonlocal cancelled
            try:
                await gate.wait()
            except asyncio.CancelledError:
                cancelled = True
                raise

        bridge._turn_task = asyncio.create_task(slow_turn())
        await asyncio.sleep(0)

        # Single 42.67ms loud click (1364B) followed by 800ms silence
        await bridge.send_pcm16(pcm16_tone(42.67, 0.08)[:1364])
        for c in chunk_bytes(pcm16_silence(800), 1364):
            await bridge.send_pcm16(c)
        await asyncio.sleep(0.02)

        assert transport.stt_calls == []
        assert cancelled is False
        assert not bridge._turn_task.done()
        assert not any(ev.get("type") == "interrupted" for ev in events)

        gate.set()
        await bridge._turn_task
        await bridge.close()

    asyncio.run(_run())


@pytest.mark.parametrize("chunk_size", [1364, 4096, 1365])  # 42.67ms, 128ms, odd-byte chunks
def test_mid_sentence_pause_not_chopped_across_chunk_sizes(monkeypatch, chunk_size):
    async def _run():
        patch_bridge_deps(monkeypatch)
        transport = MockContaboTransport()
        bridge, events, audio_chunks = await connect_mock_bridge(monkeypatch, transport)

        # 300ms silence -> 350ms speech -> 450ms pause -> 350ms speech -> 850ms silence
        stream = (
            pcm16_silence(300)
            + pcm16_tone(350, 0.06)
            + pcm16_silence(450)
            + pcm16_tone(350, 0.06)
            + pcm16_silence(850)
        )
        for c in chunk_bytes(stream, chunk_size):
            await bridge.send_pcm16(c)

        assert bridge._turn_task is not None
        await bridge._turn_task
        await bridge.close()

        assert len(transport.stt_calls) == 1
        # Must contain preroll + 350ms + 450ms + 350ms + 700ms hangover (~1850ms-2150ms)
        assert transport.stt_calls[0]["bytes"] >= int(1600 * 32)
        assert any(ev.get("type") == "user_transcript" for ev in events)
        assert any(ev.get("type") == "turn_complete" for ev in events)
        assert len(audio_chunks) > 0

    asyncio.run(_run())


def test_max_utterance_cap_flushes_at_15_seconds(monkeypatch):
    async def _run():
        patch_bridge_deps(monkeypatch)
        transport = MockContaboTransport()
        bridge, _, _ = await connect_mock_bridge(monkeypatch, transport)

        continuous_speech = pcm16_tone(15200, 0.06)
        for c in chunk_bytes(continuous_speech, 4096):
            await bridge.send_pcm16(c)

        assert bridge._turn_task is not None
        await bridge._turn_task
        await bridge.close()

        assert len(transport.stt_calls) == 1
        assert transport.stt_calls[0]["bytes"] >= ContaboVoiceBridge.MAX_UTTERANCE_BYTES

    asyncio.run(_run())


def test_confirmed_barge_in_vs_quiet_speech_during_playback(monkeypatch):
    async def _run():
        patch_bridge_deps(monkeypatch)
        transport = MockContaboTransport()
        bridge, events, _ = await connect_mock_bridge(monkeypatch, transport)

        gate = asyncio.Event()
        cancelled = False

        async def speaking_turn():
            nonlocal cancelled
            bridge._ai_speaking = True
            loop = asyncio.get_running_loop()
            bridge._playback_until = loop.time() + 5.0
            try:
                await gate.wait()
            except asyncio.CancelledError:
                cancelled = True
                raise
            finally:
                bridge._ai_speaking = False

        bridge._turn_task = asyncio.create_task(speaking_turn())
        await asyncio.sleep(0)

        # Quiet speech below barge_thresh (0.025) during active playback must NOT trigger barge-in
        for c in chunk_bytes(pcm16_tone(400, 0.014) + pcm16_silence(750), 1364):
            await bridge.send_pcm16(c)
        await asyncio.sleep(0.02)

        assert cancelled is False
        assert not any(ev.get("type") == "interrupted" for ev in events)
        assert transport.stt_calls == []

        # Loud speech > barge_thresh for >= 250ms triggers confirmed barge-in
        for c in chunk_bytes(pcm16_tone(300, 0.08), 1364):
            await bridge.send_pcm16(c)
        await asyncio.sleep(0.02)

        assert cancelled is True
        assert any(ev.get("type") == "interrupted" for ev in events)
        assert bridge._playback_until == 0.0
        assert bridge._client_playback_deadline == 0.0

        # Finish the barge-in utterance with 750ms silence -> STT runs!
        for c in chunk_bytes(pcm16_silence(750), 1364):
            await bridge.send_pcm16(c)
        assert bridge._turn_task is not None
        await bridge._turn_task
        assert len(transport.stt_calls) == 1
        await bridge.close()

    asyncio.run(_run())


def test_set_client_speaking_controls_playback_window(monkeypatch):
    async def _run():
        patch_bridge_deps(monkeypatch)
        transport = MockContaboTransport()
        bridge, _, _ = await connect_mock_bridge(monkeypatch, transport)

        assert bridge._is_playback_active() is False
        bridge.set_client_speaking(True)
        assert bridge._is_playback_active() is True
        bridge.set_client_speaking(False)
        assert bridge._is_playback_active() is False
        await bridge.close()

    asyncio.run(_run())


def test_concurrent_utterance_during_thinking_is_serialized_and_coalesced(monkeypatch):
    async def _run():
        patch_bridge_deps(monkeypatch)
        transport = MockContaboTransport(chat_delay=0.05)
        bridge, _, _ = await connect_mock_bridge(monkeypatch, transport)

        gate = asyncio.Event()
        first_cancelled = False

        async def thinking_turn():
            nonlocal first_cancelled
            try:
                await gate.wait()
                await bridge._drain_pending_utterances()
            except asyncio.CancelledError:
                first_cancelled = True
                raise

        bridge._turn_task = asyncio.create_task(thinking_turn())
        await asyncio.sleep(0)
        assert bridge._is_playback_active() is False

        # Send two verified utterances while thinking_turn is active -> coalesced to latest
        utt1 = pcm16_tone(350, 0.06) + pcm16_silence(750)
        utt2 = pcm16_tone(500, 0.07) + pcm16_silence(750)
        for c in chunk_bytes(utt1, 1364):
            await bridge.send_pcm16(c)
        assert bridge._pending_utterance is not None
        first_pending_len = len(bridge._pending_utterance)

        for c in chunk_bytes(utt2, 1364):
            await bridge.send_pcm16(c)
        assert bridge._pending_utterance is not None
        assert len(bridge._pending_utterance) > first_pending_len
        assert first_cancelled is False

        gate.set()
        await bridge._turn_task
        await bridge.close()

        assert first_cancelled is False
        assert len(transport.stt_calls) == 1
        assert transport.stt_calls[0]["bytes"] >= int((500 + 700) * 32)

    asyncio.run(_run())


def test_noise_floor_bounded_and_quiet_speech_heard(monkeypatch):
    async def _run():
        patch_bridge_deps(monkeypatch)
        transport = MockContaboTransport()
        bridge, _, _ = await connect_mock_bridge(monkeypatch, transport)

        # Loud noise during playback must not inflate noise floor
        bridge.set_client_speaking(True)
        for c in chunk_bytes(pcm16_tone(500, 0.004), 1364):
            await bridge.send_pcm16(c)
        bridge.set_client_speaking(False)
        assert bridge._noise_floor <= 0.008

        # Quiet speech (RMS 0.008) must be heard
        quiet_utt = pcm16_silence(300) + pcm16_tone(400, 0.008) + pcm16_silence(750)
        for c in chunk_bytes(quiet_utt, 1364):
            await bridge.send_pcm16(c)

        assert bridge._turn_task is not None
        await bridge._turn_task
        assert len(transport.stt_calls) == 1
        assert bridge._noise_floor <= 0.008
        await bridge.close()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 2. ContaboVoiceBridge Context, Multilingual, Error & Lifecycle Tests
# ---------------------------------------------------------------------------

def test_greeting_languages_directions_and_interrupt(monkeypatch):
    async def _run():
        patch_bridge_deps(monkeypatch)
        for direction, lang, expected_sub in [
            ("INBOUND", "en-US", "Thank you for calling"),
            ("OUTBOUND", "en-US", "calling from Apex Realty"),
            ("INBOUND", "ar-AE", "أهلاً بك"),
            ("OUTBOUND", "ar-AE", "بخصوص استفسارك العقاري"),
            ("INBOUND", "ur-PK", "خوش آمدید"),
            ("OUTBOUND", "ur-PK", "پراپرٹی اسسٹنٹ"),
        ]:
            transport = MockContaboTransport()
            bridge, events, audio = await connect_mock_bridge(
                monkeypatch, transport, direction=direction, language=lang, customer_name="Ali Ahmed"
            )
            assert any(ev.get("type") == "ready" and ev.get("provider") == "ollama" and ev.get("mic_expected") is True for ev in events)
            sys_content = bridge._history[0]["content"]
            assert direction in sys_content
            assert "Ali Ahmed" in sys_content
            assert lang in sys_content

            await bridge.trigger_greeting()
            ai_ev = [ev for ev in events if ev.get("type") == "ai_transcript"]
            assert ai_ev and expected_sub in ai_ev[0]["text"]
            assert any(ev.get("type") == "turn_complete" for ev in events)
            assert len(audio) > 0
            await bridge.close()

        # Interrupt mid-greeting cancels _turn_task cleanly
        transport = MockContaboTransport()
        slow_audio_gate = asyncio.Event()
        events2: list[dict] = []

        async def slow_on_audio(_pcm: bytes):
            await slow_audio_gate.wait()

        async def on_ev2(ev: dict):
            events2.append(ev)

        bridge2 = ContaboVoiceBridge(make_tenant(), make_call_ctx(), on_audio=slow_on_audio, on_event=on_ev2)
        monkeypatch.setattr(
            realtime_voice.httpx,
            "AsyncClient",
            lambda *a, **kw: _REAL_ASYNC_CLIENT(transport=transport, timeout=kw.get("timeout", 30.0)),
        )
        await bridge2.connect()
        greet_task = asyncio.create_task(bridge2.trigger_greeting())
        await asyncio.sleep(0.02)
        await bridge2.interrupt()
        await greet_task
        assert any(ev.get("type") == "interrupted" for ev in events2)
        assert not any(ev.get("type") == "turn_complete" for ev in events2)
        await bridge2.close()

    asyncio.run(_run())


def test_stt_language_auto_vs_explicit_and_multilingual_crm(monkeypatch):
    async def _run():
        persisted, tool_calls = patch_bridge_deps(monkeypatch)
        # Default en-US sends language=auto to /voice-api/stt
        t_auto = MockContaboTransport(stt_text="فلیٹ کرایہ پر چاہیے 2 کمرے")
        b_auto, events_auto, _ = await connect_mock_bridge(monkeypatch, t_auto, language="en-US")
        for c in chunk_bytes(pcm16_tone(350, 0.06) + pcm16_silence(750), 2048):
            await b_auto.send_pcm16(c)
        await b_auto._turn_task
        assert t_auto.stt_calls[0]["language"] == "auto"
        assert any(name == "search_properties" and args.get("purpose") == "RENT" and args.get("bedrooms") == 2 for name, args in tool_calls)
        assert ("CUSTOMER", "فلیٹ کرایہ پر چاہیے 2 کمرے") in persisted
        assert any(role == "ASSISTANT" for role, _ in persisted)
        await b_auto.close()

        # Explicit ar-AE preserves language=ar-AE and triggers Arabic viewing request with preferred_time_text
        tool_calls.clear()
        t_ar = MockContaboTransport()
        b_ar, events_ar, _ = await connect_mock_bridge(monkeypatch, t_ar, language="ar-AE")
        b_ar.call_ctx["last_property_ids"] = ["prop-99"]
        await b_ar.send_text("أريد حجز موعد معاينة غداً مساءً")
        await b_ar._turn_task
        assert any(name == "request_viewing" and args.get("preferred_time_text") for name, args in tool_calls)
        assert any(ev.get("type") == "schedule_link" and ev.get("url") == "https://example.test/v/tok123" for ev in events_ar)
        await b_ar.close()

        # Explicit ur-PK preserves language=ur-PK in STT
        t_ur = MockContaboTransport(stt_text="Hello")
        b_ur, _, _ = await connect_mock_bridge(monkeypatch, t_ur, language="ur-PK")
        for c in chunk_bytes(pcm16_tone(350, 0.06) + pcm16_silence(750), 2048):
            await b_ur.send_pcm16(c)
        await b_ur._turn_task
        assert t_ur.stt_calls[0]["language"] == "ur-PK"
        await b_ur.close()

    asyncio.run(_run())


def test_ollama_http_500_cleans_up_tts_task_and_emits_error(monkeypatch):
    async def _run():
        patch_bridge_deps(monkeypatch)
        transport = MockContaboTransport(ollama_status=500)
        bridge, events, _ = await connect_mock_bridge(monkeypatch, transport)

        await bridge.send_text("Show me apartments")
        await bridge._turn_task
        assert any(ev.get("type") == "error" for ev in events)
        assert bridge._ai_speaking is False
        await bridge.close()

    asyncio.run(_run())


def test_create_voice_bridge_routing(monkeypatch):
    patch_bridge_deps(monkeypatch, provider="ollama")
    b1 = create_voice_bridge(make_tenant(), make_call_ctx(), on_audio=lambda b: None, on_event=lambda e: None)
    assert isinstance(b1, ContaboVoiceBridge)

    patch_bridge_deps(monkeypatch, provider="gemini")
    b2 = create_voice_bridge(make_tenant(), make_call_ctx(), on_audio=lambda b: None, on_event=lambda e: None)
    assert isinstance(b2, GeminiLiveBridge)


# ---------------------------------------------------------------------------
# 3. GeminiLiveBridge Tool-Call & Resilience Tests
# ---------------------------------------------------------------------------

class FakeGeminiWS:
    def __init__(self, incoming: list[str], fail_send_after: int | None = None):
        self.sent: list[str] = []
        self._incoming = list(incoming)
        self._fail_send_after = fail_send_after
        self.closed = False

    async def send(self, msg: str) -> None:
        if self._fail_send_after is not None and len(self.sent) >= self._fail_send_after:
            raise realtime_voice.websockets.ConnectionClosed(None, None)
        self.sent.append(msg)

    async def recv(self) -> str:
        return json.dumps({"setupComplete": {}})

    async def close(self) -> None:
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        if not self._incoming:
            raise realtime_voice.websockets.ConnectionClosed(None, None)
        return self._incoming.pop(0)


def test_gemini_live_bridge_tools_and_resilience(monkeypatch):
    async def _run():
        persisted, tool_calls = patch_bridge_deps(monkeypatch, provider="gemini")
        incoming = [
            json.dumps({
                "toolCall": {
                    "functionCalls": [
                        {"id": "tc1", "name": "request_viewing", "args": {"property_id": "prop-1", "preferred_time_text": "tomorrow"}}
                    ]
                }
            }),
            json.dumps({
                "serverContent": {
                    "inputTranscription": {"text": "Book a viewing"},
                    "outputTranscription": {"text": "Booked for tomorrow."},
                    "modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": "AAAA"}}]},
                    "turnComplete": True,
                }
            }),
        ]
        fake_ws = FakeGeminiWS(incoming)

        async def fake_connect(*a, **kw):
            return fake_ws

        monkeypatch.setattr(realtime_voice.websockets, "connect", fake_connect)

        events: list[dict] = []
        audio: list[bytes] = []

        async def on_audio(b: bytes):
            audio.append(b)

        async def on_event(ev: dict):
            events.append(ev)

        bridge = GeminiLiveBridge(make_tenant(), make_call_ctx(), on_audio=on_audio, on_event=on_event)
        await bridge.connect()
        assert any(ev.get("type") == "ready" and ev.get("provider") == "gemini" for ev in events)

        await bridge._recv_task
        assert any(name == "request_viewing" for name, _ in tool_calls)
        assert any(ev.get("type") == "schedule_link" for ev in events)
        assert any(ev.get("type") == "turn_complete" for ev in events)
        assert audio == [b"\x00\x00\x00"]
        assert ("CUSTOMER", "Book a viewing") in persisted
        assert ("ASSISTANT", "Booked for tomorrow.") in persisted

        # Odd-byte send_pcm16 & ConnectionClosed resilience
        fake_ws._fail_send_after = len(fake_ws.sent)
        await bridge.send_pcm16(b"\x01\x02\x03")
        await bridge.send_text("hello")
        bridge.set_client_speaking(True)
        await bridge.interrupt()
        await bridge.close()
        assert fake_ws.closed is True

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 4. FastAPI WebSocket Route & VoiceTestService Integration Tests
# ---------------------------------------------------------------------------

def build_ws_test_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret-key")

    @app.post("/__test_session")
    async def set_sess(request: Request):
        body = await request.json()
        request.session.clear()
        for k, v in body.items():
            request.session[k] = v
        return {"ok": True}

    app.include_router(tenant_routes.router)
    return app


def test_voice_test_ws_auth_ownership_lifecycle_and_nonblocking_controls(monkeypatch):
    app = build_ws_test_app()
    tenant = make_tenant()
    active_user = {"id": "user-1", "status": "ACTIVE", "role": "AGENT", "role_code": "AGENT", "permissions": ["calls.manage"]}
    call_row = {
        "id": "call-1",
        "direction": "INBOUND",
        "customer_name": "Sara Khan",
        "customer_phone": "+971501234567",
        "status": "IN_PROGRESS",
        "brain_session_id": "sess-1",
        "created_by": "user-1",
        "campaign_name": "AGENTOS_BROWSER_VOICE_TEST",
        "ended_at": None,
    }
    voice_state = {"state": {"call_language": "en-US", "customer_email": "sara@example.com"}}

    monkeypatch.setattr(tenant_routes.service, "get_tenant_by_slug", lambda slug: tenant if slug == "apex" else None)
    monkeypatch.setattr(tenant_routes.service, "ensure_workspace_ready", lambda t: t if t else (_ for _ in ()).throw(ValueError("Workspace not found.")))
    monkeypatch.setattr(tenant_routes.service, "get_user", lambda t, uid: active_user if uid == "user-1" else None)
    monkeypatch.setattr(tenant_routes.twilio_voice, "_voice_state", lambda t, cid: (dict(call_row), dict(voice_state)) if cid == "call-1" else None)

    with TestClient(app) as client:
        # 1. Missing session -> 4401
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-1") as ws:
            ev = ws.receive_json()
            assert ev["type"] == "error"
            with pytest.raises(Exception):
                ws.receive_json()

        # Set valid session
        client.post("/__test_session", json={"tenant_slug": "apex", "tenant_user_id": "user-1"})

        # 2. Inactive user -> 4401
        active_user["status"] = "SUSPENDED"
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-1") as ws:
            ev = ws.receive_json()
            assert ev["type"] == "error"
        active_user["status"] = "ACTIVE"

        # 3. Missing calls.manage permission -> 4403
        active_user["permissions"] = ["calls.view"]
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-1") as ws:
            ev = ws.receive_json()
            assert ev["type"] == "error"
            assert "calls.manage" in ev["message"]
        active_user["permissions"] = ["calls.manage"]

        # 4. Call not found -> 4404
        with client.websocket_connect("/t/apex/api/voice-test/ws/missing-call") as ws:
            ev = ws.receive_json()
            assert ev["type"] == "error"

        # 5. Wrong owner -> 4403
        call_row["created_by"] = "other-user"
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-1") as ws:
            ev = ws.receive_json()
            assert ev["type"] == "error"
        call_row["created_by"] = "user-1"

        # 6. Ended call -> 4409
        call_row["status"] = "COMPLETED"
        with client.websocket_connect("/t/apex/api/voice-test/ws/call-1") as ws:
            ev = ws.receive_json()
            assert ev["type"] == "error"
            assert "ended" in ev["message"].lower()
        call_row["status"] = "IN_PROGRESS"

        # 7. Active session: non-blocking greeting + interrupt + playback + text + binary PCM16
        recorded_actions: list[tuple] = []
        greeting_release = asyncio.Event()

        class FakeBridge:
            def __init__(self, t, ctx, *, on_audio, on_event):
                self.on_audio = on_audio
                self.on_event = on_event

            async def connect(self):
                await self.on_event({"type": "ready", "provider": "ollama", "mic_expected": True})

            async def trigger_greeting(self):
                try:
                    await greeting_release.wait()
                    await self.on_event({"type": "turn_complete"})
                except asyncio.CancelledError:
                    recorded_actions.append(("greeting_cancelled",))

            async def send_pcm16(self, data: bytes):
                recorded_actions.append(("pcm", len(data)))

            async def send_text(self, text: str):
                recorded_actions.append(("text", text))
                await self.on_event({"type": "user_transcript", "text": text})

            async def interrupt(self):
                recorded_actions.append(("interrupt",))
                await self.on_event({"type": "interrupted"})

            def set_client_speaking(self, speaking: bool):
                recorded_actions.append(("playback", speaking))

            async def close(self):
                recorded_actions.append(("close",))

        monkeypatch.setattr(tenant_routes.realtime_voice, "create_voice_bridge", lambda t, ctx, *, on_audio, on_event: FakeBridge(t, ctx, on_audio=on_audio, on_event=on_event))

        with client.websocket_connect("/t/apex/api/voice-test/ws/call-1") as ws:
            ready_ev = ws.receive_json()
            assert ready_ev == {"type": "ready", "provider": "ollama", "mic_expected": True}

            # Send interrupt immediately BEFORE greeting_release is set -> proves receive loop is non-blocking!
            ws.send_json({"type": "interrupt"})
            assert ws.receive_json() == {"type": "interrupted"}

            ws.send_json({"type": "playback", "speaking": True})
            ws.send_json({"type": "playback", "speaking": False})
            ws.send_bytes(b"\x01\x02\x03\x04\x05")  # odd byte length forwarded safely
            ws.send_json({"type": "text", "text": "Looking for a villa"})
            assert ws.receive_json() == {"type": "user_transcript", "text": "Looking for a villa"}

        assert ("interrupt",) in recorded_actions
        assert ("playback", True) in recorded_actions
        assert ("playback", False) in recorded_actions
        assert ("pcm", 5) in recorded_actions
        assert ("text", "Looking for a villa") in recorded_actions
        assert ("close",) in recorded_actions


def test_voice_test_service_helpers(monkeypatch):
    # local_brain_status for ollama vs missing
    with patch.object(
        voice_test_service,
        "get_provider_config",
        return_value={"provider": "ollama", "model": "qwen2.5:7b", "endpoint": "http://207.180.255.202:11435/api/generate", "enabled": True},
    ):
        st = voice_test_service.local_brain_status(make_tenant())
        assert st["ready"] is True

    assert "السلام علیکم" in voice_test_service._opening_greeting("Apex Realty", "Sara", "OUTBOUND", "ur-PK")
    assert "مرحباً" in voice_test_service._opening_greeting("Apex Realty", "Sara", "OUTBOUND", "ar-AE")

    # get_call_access fetches row via tenant_conn
    @contextmanager
    def fake_conn(_tenant):
        class _Cur:
            def fetchone(self):
                return {"id": "c1", "created_by": "u1", "campaign_name": "AGENTOS_BROWSER_VOICE_TEST", "status": "IN_PROGRESS", "ended_at": None}

        class _Conn:
            def execute(self, sql, params):
                return _Cur()

        yield _Conn()

    with patch.object(voice_test_service, "tenant_conn", fake_conn):
        acc = voice_test_service.get_call_access(make_tenant(), "c1")
        assert acc["campaign_name"] == "AGENTOS_BROWSER_VOICE_TEST"

    # Malformed UUID (sqlstate 22P02) is handled cleanly without 500
    @contextmanager
    def bad_uuid_conn(_tenant):
        class _ErrConn:
            def execute(self, sql, params):
                exc = RuntimeError("invalid input syntax for type uuid")
                exc.sqlstate = "22P02"
                raise exc

        yield _ErrConn()

    with patch.object(voice_test_service, "tenant_conn", bad_uuid_conn):
        assert voice_test_service.get_call_access(make_tenant(), "not-a-uuid") is None
        assert voice_test_service.end_session(make_tenant(), {"id": "u1"}, "not-a-uuid") is None


def test_greeting_tts_failure_emits_error_and_drains_pending_utterance(monkeypatch):
    async def _run():
        patch_bridge_deps(monkeypatch)
        transport = MockContaboTransport()

        orig_handle = transport.handle_async_request

        async def flaky_handle(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/voice-api/tts":
                await asyncio.sleep(0.03)
                raise httpx.ConnectError("TTS down")
            return await orig_handle(request)

        transport.handle_async_request = flaky_handle
        bridge, events, _ = await connect_mock_bridge(monkeypatch, transport)

        greet_task = asyncio.create_task(bridge.trigger_greeting())
        await asyncio.sleep(0.01)
        bridge._pending_utterance = pcm16_tone(400, 0.06)
        await greet_task
        await bridge.close()

        assert any(ev.get("type") == "error" for ev in events)
        assert len(transport.stt_calls) == 1

    asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
