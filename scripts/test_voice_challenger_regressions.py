"""Gate 2 Challenger Regression Tests for Voice-Test & VoiceBridge."""
from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import threading
import time
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
import websockets

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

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

from backend.brain import realtime_voice  # noqa: E402
from backend.brain.realtime_voice import ContaboVoiceBridge, GeminiLiveBridge  # noqa: E402


def _pcm16_tone(ms: float, rms_target: float, freq: float = 440.0, sample_rate: int = 16000) -> bytes:
    n_samples = max(1, int(round(ms * sample_rate / 1000.0)))
    amp = min(32767.0, rms_target * math.sqrt(2.0) * 32768.0)
    samples = [
        int(max(-32768, min(32767, round(amp * math.sin(2.0 * math.pi * freq * i / sample_rate)))))
        for i in range(n_samples)
    ]
    return struct.pack(f"<{n_samples}h", *samples)


def _pcm16_silence(ms: float, sample_rate: int = 16000) -> bytes:
    n_samples = max(1, int(round(ms * sample_rate / 1000.0)))
    return b"\x00\x00" * n_samples


def _make_bridge(events: list[dict], stt_payloads: list[bytes]):
    async def _on_audio(_b: bytes) -> None:
        return None

    async def _on_event(ev: dict) -> None:
        events.append(ev)

    bridge = ContaboVoiceBridge(
        {"id": "t1", "slug": "apex", "business_name": "Apex Realty"},
        {"call_id": "c1", "direction": "INBOUND", "language": "en-US", "customer_name": "Ali"},
        on_audio=_on_audio,
        on_event=_on_event,
    )
    bridge._history = [{"role": "system", "content": "sys"}]

    class _FakeResp:
        def __init__(self, status_code=200, json_data=None, content=b""):
            self.status_code = status_code
            self._json = json_data or {}
            self.content = content

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return self._json

    class _FakeStream:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        async def aiter_lines(self):
            yield json.dumps({"message": {"content": "Okay."}})

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

    class _FakeHttp:
        async def post(self, url: str, **kw):
            if "/voice-api/stt" in url:
                stt_payloads.append(kw.get("content", b""))
                return _FakeResp(200, {"text": "test speech", "language": "en"})
            if "/voice-api/tts" in url:
                return _FakeResp(200, content=b"\x01\x00" * 1200)
            return _FakeResp(404)

        def stream(self, _method: str, _url: str, **_kw):
            return _FakeStream()

        async def aclose(self) -> None:
            return None

    bridge._http = _FakeHttp()
    return bridge


@pytest.mark.asyncio
async def test_contabo_sub_barge_playback_echo_does_not_leak_to_stt() -> None:
    """Audio between speech_thresh and barge_thresh captured only during playback must not leak to STT after playback stops."""
    events: list[dict] = []
    stt_payloads: list[bytes] = []
    bridge = _make_bridge(events, stt_payloads)

    with patch.object(realtime_voice, "_persist_turn_message", return_value=None):
        bridge.set_client_speaking(True)
        # 500ms of speaker echo at RMS 0.015 (> speech_thresh ~0.0066, < barge_thresh 0.025)
        for _ in range(5):
            await bridge.send_pcm16(_pcm16_tone(100, 0.015))
        assert not any(ev.get("type") == "interrupted" for ev in events)

        # Playback ends, followed by 800ms silence
        bridge.set_client_speaking(False)
        for _ in range(8):
            await bridge.send_pcm16(_pcm16_silence(100))
        await asyncio.sleep(0.05)

    assert stt_payloads == [], f"Sub-barge playback echo leaked to STT: {len(stt_payloads)} calls"


@pytest.mark.asyncio
async def test_contabo_trigger_greeting_tts_error_handled_and_drains_pending() -> None:
    """If Contabo TTS fails during trigger_greeting(), it must not raise an unhandled task error and must still emit error/drain pending utterances."""
    events: list[dict] = []
    stt_payloads: list[bytes] = []
    bridge = _make_bridge(events, stt_payloads)

    class _FailingTtsHttp:
        async def post(self, url: str, **kw):
            if "/voice-api/tts" in url:
                await asyncio.sleep(0.03)
                raise httpx.ConnectError("Contabo TTS unreachable")
            if "/voice-api/stt" in url:
                stt_payloads.append(kw.get("content", b""))
                return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: {"text": "hi"})
            raise AssertionError(url)

        def stream(self, _m, _u, **_kw):
            class _S:
                async def __aenter__(self): return self
                async def __aexit__(self, *a): return None
                def raise_for_status(self): pass
                async def aiter_lines(self):
                    yield json.dumps({"message": {"content": "Reply."}})
            return _S()

        async def aclose(self):
            return None

    bridge._http = _FailingTtsHttp()

    with patch.object(realtime_voice, "_persist_turn_message", return_value=None):
        greeting_task = asyncio.create_task(bridge.trigger_greeting())
        await asyncio.sleep(0.01)
        bridge._pending_utterance = _pcm16_tone(400, 0.05)
        await greeting_task  # Must not raise unhandled ConnectError

    assert any(ev.get("type") in {"error", "turn_complete"} for ev in events), events
    assert len(stt_payloads) == 1, "Pending utterance should still be drained after greeting TTS failure"


@pytest.mark.asyncio
async def test_contabo_send_text_racing_with_close_does_not_spawn_post_close_task() -> None:
    """If bridge.close() runs while send_text() is awaiting DB persistence, send_text() must not create a post-close _turn_task."""
    events: list[dict] = []
    stt_payloads: list[bytes] = []
    bridge = _make_bridge(events, stt_payloads)

    persist_entered = threading.Event()
    release_persist = threading.Event()

    def _blocking_persist(*_a, **_kw) -> None:
        persist_entered.set()
        release_persist.wait(timeout=2.0)

    with patch.object(realtime_voice, "_persist_turn_message", side_effect=_blocking_persist):
        t = asyncio.create_task(bridge.send_text("Hello before close"))
        for _ in range(50):
            if persist_entered.is_set():
                break
            await asyncio.sleep(0.005)
        assert persist_entered.is_set()

        await bridge.close()
        release_persist.set()
        await t

    assert bridge._turn_task is None, "send_text() spawned a _turn_task after bridge.close() already ran"


@pytest.mark.asyncio
async def test_contabo_max_utterance_cap_clears_stale_preroll() -> None:
    """When continuous >15s speech flushes at MAX_UTTERANCE_BYTES, the next utterance must not prepend 15s-old stale _preroll audio."""
    events: list[dict] = []
    stt_payloads: list[bytes] = []
    bridge = _make_bridge(events, stt_payloads)

    with patch.object(realtime_voice, "_persist_turn_message", return_value=None):
        # 300ms marker tone below speech_thresh (amp=100 -> RMS ~0.00305 <= 0.0066) enters _preroll
        marker_chunk = struct.pack("<1600h", *([100] * 1600))
        for _ in range(3):
            await bridge.send_pcm16(marker_chunk)

        # 15.1s continuous loud speech hits MAX_UTTERANCE_BYTES (480,000 bytes)
        speech_chunk = _pcm16_tone(100, 0.08)
        for _ in range(151):
            await bridge.send_pcm16(speech_chunk)
        # 200ms more speech + 800ms silence to finalize second chunk
        for _ in range(2):
            await bridge.send_pcm16(speech_chunk)
        for _ in range(8):
            await bridge.send_pcm16(_pcm16_silence(100))
        await asyncio.sleep(0.05)

    assert len(stt_payloads) >= 2
    second_first_sample = struct.unpack("<h", stt_payloads[1][:2])[0]
    assert second_first_sample != 100, "Second utterance after 15s cap prepended 15s-old stale _preroll audio"


@pytest.mark.asyncio
async def test_gemini_unexpected_ws_close_flushes_transcripts_and_emits_error() -> None:
    """Unexpected Gemini Live ConnectionClosed must flush buffered transcripts and notify the client."""
    events: list[dict] = []
    persisted: list[tuple[str, str]] = []

    async def _on_audio(_b: bytes) -> None:
        return None

    async def _on_event(ev: dict) -> None:
        events.append(ev)

    bridge = GeminiLiveBridge({"id": "t1"}, {"call_id": "c1"}, on_audio=_on_audio, on_event=_on_event)

    class _DroppingWs:
        def __init__(self):
            self._count = 0

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self._count == 0:
                self._count += 1
                return json.dumps({"serverContent": {"inputTranscription": {"text": "Hello Gemini"}}})
            raise websockets.ConnectionClosed(None, None)

        async def send(self, _m: str) -> None:
            return None

        async def close(self) -> None:
            return None

    bridge.ws = _DroppingWs()
    with patch.object(realtime_voice, "_persist_turn_message", side_effect=lambda _t, _c, r, txt: persisted.append((r, txt))):
        await bridge._receive_loop()

    assert persisted == [("CUSTOMER", "Hello Gemini")], "Buffered transcript was not flushed on unexpected WS drop"
    assert any(ev.get("type") == "error" for ev in events), "Client was not notified when Gemini WS closed unexpectedly"


def test_js_ws_connect_timeout_triggers_even_when_ws_handshake_is_open() -> None:
    """connectTimer in tenant_voice_test.js must fire if WS is OPEN but server never sends 'ready' within 12s."""
    node = shutil.which("node")
    assert node, "Node.js required"
    js_path = ROOT_DIR / "backend" / "static" / "js" / "tenant_voice_test.js"

    script = r"""
const fs = require('fs');
const vm = require('vm');
const jsCode = fs.readFileSync(%s, 'utf8');
const listeners = {};
const els = {};
const makeEl = (id) => ({
  id, disabled: false, hidden: false, checked: true,
  value: id === '#voiceCustomerName' ? 'Ali' : (id === '#voiceDirection' ? 'INBOUND' : 'en-US'),
  textContent: '', className: '',
  addEventListener: (ev, fn) => { listeners[id + ':' + ev] = fn; },
  querySelector: () => null, append: () => {},
});
const getEl = (sel) => (els[sel] || (els[sel] = makeEl(sel)));
const timers = [];
const wsInstances = [];
class FakeWebSocket {
  static OPEN = 1; static CLOSED = 3;
  constructor(url) { this.url = url; this.readyState = FakeWebSocket.OPEN; this.closedCalled = false; wsInstances.push(this); }
  send() {}
  close() { this.closedCalled = true; this.readyState = FakeWebSocket.CLOSED; if (this.onclose) this.onclose(); }
}
const sandbox = {
  console, encodeURIComponent, JSON, Math, Date, Number, Boolean, String, Array,
  Float32Array, Int16Array, ArrayBuffer, URL, FormData: class FormData {}, Blob: undefined,
  WebSocket: FakeWebSocket,
  location: { protocol: 'https:', host: 'example.com' },
  navigator: { mediaDevices: null },
  fetch: async () => ({ ok: true, json: async () => ({ call_id: 'c1', direction: 'INBOUND', customer_name: 'Ali' }) }),
  setTimeout: (fn, ms) => { const id = timers.length + 1; timers.push({ id, fn, ms, cleared: false }); return id; },
  clearTimeout: (id) => { const t = timers.find(x => x.id === id); if (t) t.cleared = true; },
  document: { body: { dataset: { tenantSlug: 'apex', localBrainReady: 'true' } }, querySelector: getEl, createElement: () => makeEl('dyn') },
  window: {},
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.runInNewContext(jsCode, sandbox);
(async () => {
  await listeners['#voiceStart:click']();
  const connectTimer = timers.find(t => t.ms === 12000 && !t.cleared);
  if (!connectTimer) throw new Error('connectTimer not scheduled');
  connectTimer.fn();
  console.log(JSON.stringify({ closedCalled: wsInstances[0].closedCalled, status: els['#voiceStatus'].textContent }));
})();
""" % json.dumps(str(js_path))

    proc = subprocess.run(
        [node, "-e", script],
        cwd=str(ROOT_DIR),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip())
    assert out["closedCalled"] is True, f"connectTimer ignored stalled OPEN WebSocket (status={out['status']!r})"
