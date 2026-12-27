from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import math
import os
import random
import struct
import sys
import threading
import types
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
try:
    import pytest
except ImportError:
    pytest = None

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_contabo_server_with_stubs():
    """Load deploy/contabo/agentos-voice-server.py with lightweight mock models for offline unit tests."""
    import numpy as np

    calls: dict[str, list[Any]] = {"stt": [], "kokoro": [], "piper": []}
    main_tid = threading.get_ident()

    class FakeWhisperModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, pcm, **kwargs):
            tid = threading.get_ident()
            calls["stt"].append({"len": len(pcm), "kwargs": dict(kwargs), "off_main_thread": tid != main_tid})
            seg = types.SimpleNamespace(text="Two bedroom apartment in Dubai Marina")
            info = types.SimpleNamespace(language=kwargs.get("language") or "en")
            return [seg], info

    class FakeKokoro:
        def __init__(self, *args, **kwargs):
            pass

        def create(self, text, voice="af_heart", speed=1.0, lang="en-us"):
            calls["kokoro"].append({"text": text, "voice": voice, "lang": lang})
            samples = (0.1 * np.sin(np.linspace(0, 2 * math.pi * 440 * 0.25, 6000))).astype(np.float32)
            return samples, 24000

    class FakePiperVoice:
        def __init__(self):
            self.config = types.SimpleNamespace(sample_rate=22050)

        @classmethod
        def load(cls, *args, **kwargs):
            return cls()

        def synthesize(self, text):
            calls["piper"].append({"text": text})
            arr = (0.1 * np.sin(np.linspace(0, 2 * math.pi * 330 * 0.25, 5512))).astype(np.float32)
            yield types.SimpleNamespace(audio_float_array=arr)

    saved: dict[str, Any] = {}
    fake_modules = {
        "faster_whisper": types.ModuleType("faster_whisper"),
        "kokoro_onnx": types.ModuleType("kokoro_onnx"),
        "piper": types.ModuleType("piper"),
    }
    fake_modules["faster_whisper"].WhisperModel = FakeWhisperModel
    fake_modules["kokoro_onnx"].Kokoro = FakeKokoro
    fake_modules["piper"].PiperVoice = FakePiperVoice

    for name, mod in fake_modules.items():
        saved[name] = sys.modules.get(name)
        sys.modules[name] = mod

    try:
        spec = importlib.util.spec_from_file_location(
            "contabo_voice_server_test",
            str(ROOT / "deploy" / "contabo" / "agentos-voice-server.py"),
        )
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod, calls
    finally:
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


def test_contabo_server_contract_offline():
    """Verify deploy/contabo/agentos-voice-server.py contract offline with FastAPI TestClient."""
    from fastapi.testclient import TestClient

    srv, calls = _load_contabo_server_with_stubs()
    with TestClient(srv.app) as client:
        h = client.get("/voice-api/health")
        assert h.status_code == 200
        assert h.json()["ok"] is True

        # Empty & punctuation-only TTS must return 200 b"" without invoking Kokoro/Piper
        for bad in ("", "   ", "...", "!!! ؟؟؟", "---***"):
            r = client.post("/voice-api/tts", json={"text": bad, "language": "en-US", "voice": "af_heart"})
            assert r.status_code == 200
            assert r.content == b""
        assert len(calls["kokoro"]) == 0
        assert len(calls["piper"]) == 0

        # English TTS -> Kokoro, 24kHz PCM16 even bytes
        r_en = client.post("/voice-api/tts", json={"text": "Hello Dubai Marina", "language": "en-US", "voice": "af_heart"})
        assert r_en.status_code == 200
        assert len(r_en.content) > 0 and len(r_en.content) % 2 == 0
        assert len(calls["kokoro"]) == 1

        # Urdu Arabic-script TTS with پ چ گ ے -> Piper
        r_ur = client.post("/voice-api/tts", json={"text": "پ چ گ ے اپارٹمنٹ", "language": "ur-PK", "voice": "af_heart"})
        assert r_ur.status_code == 200
        assert len(r_ur.content) > 0 and len(r_ur.content) % 2 == 0
        assert len(calls["piper"]) == 1

        # Short STT (<1600 bytes) returns empty without calling Whisper
        r_short = client.post("/voice-api/stt?language=auto", content=b"\x01\x00" * 400)
        assert r_short.status_code == 200
        assert r_short.json()["text"] == ""
        assert len(calls["stt"]) == 0

        # Odd-byte STT (3201 bytes) succeeds safely and does NOT pass initial_prompt for auto/ar/ur
        for lang, expect_prompt in (("auto", False), ("ar-AE", False), ("ur-PK", False), ("en-US", True)):
            r_stt = client.post(f"/voice-api/stt?language={lang}", content=b"\x10\x00" * 1600 + b"\x7f")
            assert r_stt.status_code == 200
            assert r_stt.json()["text"]
            last = calls["stt"][-1]
            assert last["len"] == 1600
            assert last["off_main_thread"] is True
            has_prompt = "initial_prompt" in last["kwargs"]
            assert has_prompt is expect_prompt, f"lang={lang} initial_prompt={has_prompt} expected={expect_prompt}"


# ----------------- Live E2E Pipeline Helpers -----------------


def _resample_24k_to_16k(pcm24: bytes) -> bytes:
    even_len = (len(pcm24) // 2) * 2
    n24 = even_len // 2
    if n24 <= 0:
        return b""
    samples24 = struct.unpack(f"<{n24}h", pcm24[:even_len])
    n16 = max(1, int(round(n24 * 16000.0 / 24000.0)))
    out: list[int] = []
    for i in range(n16):
        pos = i * (n24 - 1) / max(1, n16 - 1) if n16 > 1 else 0.0
        lo = int(math.floor(pos))
        hi = min(n24 - 1, lo + 1)
        frac = pos - lo
        val = samples24[lo] * (1.0 - frac) + samples24[hi] * frac
        out.append(max(-32768, min(32767, int(round(val)))))
    return struct.pack(f"<{n16}h", *out)


def _noise_pcm16(ms: int, rms: float = 0.002, seed: int = 42) -> bytes:
    rng = random.Random(seed)
    n = int(16000 * ms / 1000)
    amp = int(rms * 32768 * 1.732)
    vals = [rng.randint(-amp, amp) for _ in range(n)]
    return struct.pack(f"<{n}h", *vals)


def _add_noise(pcm16: bytes, rms: float = 0.002, seed: int = 7) -> bytes:
    rng = random.Random(seed)
    n = len(pcm16) // 2
    samples = struct.unpack(f"<{n}h", pcm16[: n * 2])
    amp = int(rms * 32768 * 1.732)
    mixed = [max(-32768, min(32767, s + rng.randint(-amp, amp))) for s in samples]
    return struct.pack(f"<{n}h", *mixed)


def _build_42ms_stream_with_pause(pcm16_speech: bytes, pause_ms: int = 400) -> list[bytes]:
    """Split speech into two halves separated by a realistic mid-sentence pause + trailing silence."""
    even_len = (len(pcm16_speech) // 2) * 2
    mid = ((even_len // 2) // 2) * 2
    part1 = _add_noise(pcm16_speech[:mid], rms=0.002, seed=11)
    part2 = _add_noise(pcm16_speech[mid:even_len], rms=0.002, seed=12)
    lead_in = _noise_pcm16(180, rms=0.0018, seed=10)
    mid_pause = _noise_pcm16(pause_ms, rms=0.0018, seed=13)
    tail_silence = _noise_pcm16(950, rms=0.0018, seed=14)
    full = lead_in + part1 + mid_pause + part2 + tail_silence
    chunk_bytes = 1364  # ~42.67ms @ 16kHz PCM16 mono
    return [full[i : i + chunk_bytes] for i in range(0, len(full), chunk_bytes)]


async def _run_live_contabo_bridge_e2e(contabo_base: str) -> dict[str, Any]:
    """Exercise English, Arabic, and Urdu simulated spoken utterances through ContaboVoiceBridge."""
    from backend.brain import realtime_voice

    # Verify Contabo voice server endpoints directly first
    async with httpx.AsyncClient(timeout=30.0) as client:
        h = await client.get(f"{contabo_base}/voice-api/health")
        h.raise_for_status()
        assert h.json().get("ok") is True

        # Empty/punctuation TTS guard
        for txt in ("", "... !!! ؟؟؟"):
            tr = await client.post(f"{contabo_base}/voice-api/tts", json={"text": txt, "language": "en-US", "voice": "af_heart"})
            assert tr.status_code == 200 and tr.content == b""

        # Odd-byte STT safety
        sr = await client.post(
            f"{contabo_base}/voice-api/stt?language=auto",
            content=b"\x01" * 1701,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert sr.status_code == 200 and "text" in sr.json()

        # Urdu glyphs TTS check
        ur_glyphs = await client.post(
            f"{contabo_base}/voice-api/tts",
            json={"text": "پ چ گ ے اپارٹمنٹ دبئی مرینا", "language": "ur-PK", "voice": "af_heart"},
        )
        assert ur_glyphs.status_code == 200
        assert len(ur_glyphs.content) > 8000 and len(ur_glyphs.content) % 2 == 0

    scenarios = [
        {
            "name": "english",
            "language": "en-US",
            "spoken_text": "Hello, I am looking for a two bedroom apartment in Dubai Marina.",
            "tts_lang": "en-US",
        },
        {
            "name": "arabic",
            "language": "ar-AE",
            "spoken_text": "مرحبا، أبحث عن شقة غرفتين في دبي مارينا.",
            "tts_lang": "ar-AE",
        },
        {
            "name": "urdu",
            "language": "ur-PK",
            "spoken_text": "السلام علیکم، مجھے دبئی مرینا میں دو بیڈروم کا فلیٹ چاہیے۔",
            "tts_lang": "ur-PK",
        },
    ]

    orig_persist = realtime_voice._persist_turn_message
    orig_known_areas = realtime_voice._known_areas
    orig_exec_tool = realtime_voice._execute_tool
    orig_get_cfg = realtime_voice.get_provider_config

    realtime_voice._persist_turn_message = lambda *a, **kw: None
    realtime_voice._known_areas = lambda tenant: ["Dubai Marina", "Downtown Dubai", "Palm Jumeirah", "Business Bay"]
    realtime_voice._execute_tool = lambda tenant, ctx, name, args: {
        "properties": [
            {
                "id": "prop-e2e-1",
                "title": "Marina Gate 2BR Residence",
                "area": "Dubai Marina",
                "bedrooms": 2,
                "price_aed": 185000,
            }
        ]
    }
    realtime_voice.get_provider_config = lambda tenant, include_secret=False: {
        "provider": "ollama",
        "model": "qwen2.5:1.5b-instruct-q4_K_M",
        "endpoint": f"{contabo_base}/api/generate",
        "enabled": True,
    }

    results: dict[str, Any] = {}
    try:
        for sc in scenarios:
            async with httpx.AsyncClient(timeout=30.0) as client:
                tts_resp = await client.post(
                    f"{contabo_base}/voice-api/tts",
                    json={"text": sc["spoken_text"], "language": sc["tts_lang"], "voice": "af_heart"},
                )
                tts_resp.raise_for_status()
                assert len(tts_resp.content) > 16000
                pcm16_speech = _resample_24k_to_16k(tts_resp.content)

            chunks = _build_42ms_stream_with_pause(pcm16_speech, pause_ms=400)
            events: list[dict[str, Any]] = []
            audio_out = bytearray()
            turn_done = asyncio.Event()

            async def on_audio(pcm24: bytes) -> None:
                audio_out.extend(pcm24)

            async def on_event(ev: dict[str, Any]) -> None:
                events.append(ev)
                if ev.get("type") == "turn_complete":
                    turn_done.set()

            bridge = realtime_voice.ContaboVoiceBridge(
                {"slug": "apex", "business_name": "Apex Realty"},
                {
                    "call_id": f"e2e-{sc['name']}",
                    "brain_session_id": f"e2e-sess-{sc['name']}",
                    "direction": "INBOUND",
                    "language": sc["language"],
                    "customer_name": "E2E Tester",
                },
                on_audio=on_audio,
                on_event=on_event,
            )
            await bridge.connect()
            try:
                for ch in chunks:
                    await bridge.send_pcm16(ch)
                await asyncio.wait_for(turn_done.wait(), timeout=60.0)
            finally:
                await bridge.close()

            user_transcripts = [e["text"] for e in events if e.get("type") == "user_transcript"]
            ai_transcript = "".join(e["text"] for e in events if e.get("type") == "ai_transcript").strip()
            errors = [e["message"] for e in events if e.get("type") == "error"]

            assert not errors, f"{sc['name']} emitted errors: {errors}"
            assert user_transcripts and user_transcripts[0].strip(), f"{sc['name']} missing user_transcript: {events}"
            assert len(user_transcripts) == 1, f"{sc['name']} fragmented into {len(user_transcripts)} turns: {user_transcripts}"
            assert ai_transcript, f"{sc['name']} missing ai_transcript: {events}"
            assert len(audio_out) > 4800 and len(audio_out) % 2 == 0, f"{sc['name']} invalid 24kHz audio output ({len(audio_out)} bytes)"

            results[sc["name"]] = {
                "user_transcript": user_transcripts[0],
                "ai_transcript": ai_transcript,
                "audio_bytes_24k": len(audio_out),
            }
    finally:
        realtime_voice._persist_turn_message = orig_persist
        realtime_voice._known_areas = orig_known_areas
        realtime_voice._execute_tool = orig_exec_tool
        realtime_voice.get_provider_config = orig_get_cfg

    return results


async def _run_live_oracle_ws_e2e(
    oracle_base: str,
    contabo_base: str,
    public_base: str | None = None,
) -> dict[str, Any]:
    """Exercise live Oracle VM HTTP/WS voice-test flow and clean up test DB records."""
    import websockets
    from itsdangerous import TimestampSigner
    import base64
    from backend.core.config import settings
    from backend.tenant import service as tenant_service

    tenant = tenant_service.ensure_workspace_ready(tenant_service.get_tenant_by_slug("apex"))
    with tenant_service.tenant_conn(tenant) as conn:
        user_row = conn.execute(
            """SELECT id, full_name, email FROM tenant_users
               WHERE status='ACTIVE'
               ORDER BY CASE WHEN role='OWNER' THEN 0 ELSE 1 END, created_at ASC
               LIMIT 1"""
        ).fetchone()
    assert user_row, "No active user found for apex tenant"

    # Build signed Starlette SessionMiddleware cookie
    payload_dict = {"tenant_slug": "apex", "tenant_user_id": str(user_row["id"])}
    b64_payload = base64.b64encode(json.dumps(payload_dict).encode("utf-8"))
    cookie_val = TimestampSigner(settings.secret).sign(b64_payload).decode("utf-8")
    cookies = {"session": cookie_val}

    # Verify HTML & cache-buster on local Oracle + optional public Cloudflare URL
    async with httpx.AsyncClient(timeout=20.0, cookies=cookies, follow_redirects=False) as http:
        page_resp = await http.get(f"{oracle_base}/t/apex/voice-test")
        assert page_resp.status_code == 200, f"GET /t/apex/voice-test -> {page_resp.status_code}"
        assert "tenant_voice_test.js?v=20261225-voice-fix1" in page_resp.text

        if public_base:
            pub_page = await http.get(f"{public_base}/t/apex/voice-test")
            assert pub_page.status_code == 200, f"Public voice-test page failed: {pub_page.status_code}"
            assert "tenant_voice_test.js?v=20261225-voice-fix1" in pub_page.text
            pub_js = await http.get(f"{public_base}/static/js/tenant_voice_test.js?v=20261225-voice-fix1")
            assert pub_js.status_code == 200, f"Public JS check failed: {pub_js.status_code}"

        # Start live voice-test session
        start_resp = await http.post(
            f"{oracle_base}/t/apex/api/voice-test/sessions",
            json={
                "customer_name": "E2E Automated Probe",
                "customer_phone": "",
                "customer_email": "",
                "consent_to_recording": True,
                "direction": "INBOUND",
                "language": "en-US",
            },
        )
        assert start_resp.status_code == 200, f"start_session failed: {start_resp.status_code} {start_resp.text}"
        sess_data = start_resp.json()
        call_id = sess_data["call_id"]
        session_id = sess_data["session_id"]

    # Synthesize simulated user utterance via Contabo TTS
    async with httpx.AsyncClient(timeout=30.0) as client:
        tts_resp = await client.post(
            f"{contabo_base}/voice-api/tts",
            json={
                "text": "Hello, do you have a two bedroom apartment in Dubai Marina?",
                "language": "en-US",
                "voice": "af_heart",
            },
        )
        tts_resp.raise_for_status()
        pcm16_speech = _resample_24k_to_16k(tts_resp.content)
    chunks = _build_42ms_stream_with_pause(pcm16_speech, pause_ms=400)

    ws_scheme = "wss" if oracle_base.startswith("https://") else "ws"
    ws_host = urlsplit(oracle_base).netloc
    ws_url = f"{ws_scheme}://{ws_host}/t/apex/api/voice-test/ws/{call_id}"

    ws_events: list[dict[str, Any]] = []
    greeting_audio = 0
    reply_audio = 0
    greeting_done = False
    reply_done = False
    got_interrupted = False

    try:
        async with websockets.connect(
            ws_url,
            additional_headers={"Cookie": f"session={cookie_val}"},
            open_timeout=15,
            close_timeout=10,
        ) as ws:
            # 1. Wait for ready + greeting turn_complete
            deadline = asyncio.get_running_loop().time() + 45.0
            while asyncio.get_running_loop().time() < deadline:
                msg = await asyncio.wait_for(ws.recv(), timeout=20.0)
                if isinstance(msg, bytes):
                    greeting_audio += len(msg)
                else:
                    ev = json.loads(msg)
                    ws_events.append(ev)
                    if ev.get("type") == "turn_complete":
                        greeting_done = True
                        break
            assert greeting_done, f"Greeting did not complete: {ws_events}"
            assert greeting_audio > 4800

            # Tell bridge client finished playback before streaming mic
            await ws.send(json.dumps({"type": "playback", "speaking": False}))
            for ch in chunks:
                await ws.send(ch)
                await asyncio.sleep(0.01)

            # 2. Wait for user_transcript + AI reply + turn_complete
            deadline = asyncio.get_running_loop().time() + 60.0
            while asyncio.get_running_loop().time() < deadline:
                msg = await asyncio.wait_for(ws.recv(), timeout=30.0)
                if isinstance(msg, bytes):
                    reply_audio += len(msg)
                else:
                    ev = json.loads(msg)
                    ws_events.append(ev)
                    if ev.get("type") == "turn_complete":
                        reply_done = True
                        break
            assert reply_done, f"Reply turn did not complete: {ws_events}"
            assert reply_audio > 4800

            # 3. Verify interrupt control message handling
            await ws.send(json.dumps({"type": "interrupt"}))
            deadline = asyncio.get_running_loop().time() + 10.0
            while asyncio.get_running_loop().time() < deadline:
                msg = await asyncio.wait_for(ws.recv(), timeout=5.0)
                if isinstance(msg, str):
                    ev = json.loads(msg)
                    ws_events.append(ev)
                    if ev.get("type") == "interrupted":
                        got_interrupted = True
                        break
            assert got_interrupted, f"Expected interrupted ack: {ws_events}"

        user_transcripts = [e["text"] for e in ws_events if e.get("type") == "user_transcript"]
        ai_transcripts = [e["text"] for e in ws_events if e.get("type") == "ai_transcript"]
        assert user_transcripts and user_transcripts[0].strip()
        assert len(ai_transcripts) >= 2
        return {
            "call_id": call_id,
            "greeting_audio_bytes": greeting_audio,
            "reply_audio_bytes": reply_audio,
            "user_transcript": user_transcripts[0],
            "got_interrupted": got_interrupted,
        }
    finally:
        # End session via REST API and clean up test rows from PostgreSQL
        try:
            async with httpx.AsyncClient(timeout=15.0, cookies=cookies) as http:
                await http.post(f"{oracle_base}/t/apex/api/voice-test/sessions/{call_id}/end")
        except Exception:
            pass
        with tenant_service.tenant_conn(tenant) as conn:
            conn.execute("DELETE FROM calls WHERE id = %s AND campaign_name = 'AGENTOS_BROWSER_VOICE_TEST'", (call_id,))
            conn.execute("DELETE FROM brain_messages WHERE session_id = %s", (session_id,))
            conn.execute("DELETE FROM brain_sessions WHERE id = %s", (session_id,))


def _live_enabled() -> bool:
    return os.getenv("AGENTOS_LIVE_VOICE_E2E", "").strip() == "1"


def test_live_voice_e2e():
    if not _live_enabled():
        if pytest is not None:
            pytest.skip("Set AGENTOS_LIVE_VOICE_E2E=1 (or run scripts/test_voice_e2e.py --live) for live Contabo/Oracle E2E tests.")
        return
    contabo_base = os.getenv("CONTABO_VOICE_URL", "http://207.180.255.202:11435").rstrip("/")
    oracle_base = os.getenv("AGENTOS_ORACLE_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    public_base = os.getenv("AGENTOS_PUBLIC_URL", "https://bunch-suse-known-desperate.trycloudflare.com").rstrip("/") or None

    bridge_res = asyncio.run(_run_live_contabo_bridge_e2e(contabo_base))
    assert set(bridge_res.keys()) == {"english", "arabic", "urdu"}

    if os.getenv("AGENTOS_SKIP_ORACLE_WS_E2E", "") != "1":
        ws_res = asyncio.run(_run_live_oracle_ws_e2e(oracle_base, contabo_base, public_base))
        assert ws_res["got_interrupted"] is True


def main() -> int:
    parser = argparse.ArgumentParser(description="Voice-test & ContaboVoiceBridge E2E verifier")
    parser.add_argument("--live", action="store_true", help="Run live Contabo/Oracle E2E checks")
    parser.add_argument("--contabo-url", default=os.getenv("CONTABO_VOICE_URL", "http://207.180.255.202:11435"))
    parser.add_argument("--oracle-url", default=os.getenv("AGENTOS_ORACLE_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--public-url", default=os.getenv("AGENTOS_PUBLIC_URL", "https://bunch-suse-known-desperate.trycloudflare.com"))
    parser.add_argument("--skip-oracle-ws", action="store_true", help="Only run live ContaboVoiceBridge E2E")
    args = parser.parse_args()

    if importlib.util.find_spec("numpy") is not None and (ROOT / "deploy" / "contabo" / "agentos-voice-server.py").exists():
        test_contabo_server_contract_offline()
        print("PASS: offline Contabo voice server contract")
    else:
        print("SKIP: offline Contabo server unit test (requires numpy and deploy/contabo/agentos-voice-server.py)")

    if not args.live and not _live_enabled():
        print("SKIP: live E2E checks (pass --live or set AGENTOS_LIVE_VOICE_E2E=1)")
        return 0

    contabo_base = args.contabo_url.rstrip("/")
    oracle_base = args.oracle_url.rstrip("/")
    public_base = args.public_url.rstrip("/") if args.public_url else None

    bridge_res = asyncio.run(_run_live_contabo_bridge_e2e(contabo_base))
    print("PASS: live ContaboVoiceBridge multilingual E2E:", json.dumps(bridge_res, ensure_ascii=False))

    if not args.skip_oracle_ws:
        ws_res = asyncio.run(_run_live_oracle_ws_e2e(oracle_base, contabo_base, public_base))
        print("PASS: live Oracle HTTP/WS E2E (test call cleaned up):", json.dumps(ws_res, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
