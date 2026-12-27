from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JS_PATH = ROOT / "backend" / "static" / "js" / "tenant_voice_test.js"
HTML_PATH = ROOT / "backend" / "templates" / "tenant_voice_test.html"


def _node_bin() -> str:
    node = shutil.which("node")
    assert node, "Node.js is required to run M2 UI tests"
    return node


def _run_node_json(script: str) -> dict:
    proc = subprocess.run(
        [_node_bin(), "-e", script],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, f"Node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(proc.stdout.strip())


def test_js_syntax_with_node_check() -> None:
    proc = subprocess.run(
        [_node_bin(), "--check", str(JS_PATH)],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"node --check failed:\n{proc.stderr}"


def test_html_ids_cache_buster_banner_and_xss_safety() -> None:
    html = HTML_PATH.read_text(encoding="utf-8")
    js = JS_PATH.read_text(encoding="utf-8")

    required_ids = [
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
        "voiceCustomerName",
        "voiceCustomerPhone",
        "voiceCustomerEmail",
        "voiceSessionTitle",
        "voiceBrowserNote",
    ]
    for el_id in required_ids:
        assert f'id="{el_id}"' in html, f"Missing id={el_id} in tenant_voice_test.html"

    # Cache-buster bumped past old 20261223-contabo-label1
    m = re.search(r'/static/js/tenant_voice_test\.js\?v=([A-Za-z0-9_-]+)', html)
    assert m, "Missing ?v= cache-buster on tenant_voice_test.js"
    assert m.group(1) != "20261223-contabo-label1", "Cache-buster must be bumped for M2"

    # Notice banner must not hardcode Gemini-only copy
    notice_match = re.search(r'<div class="voice-test-notice">(.*?)</div>', html, re.S)
    assert notice_match, "Missing .voice-test-notice banner"
    notice_html = notice_match.group(1)
    assert "Real-Time Gemini Live Voice" not in notice_html
    assert "powered by Gemini Live Native Audio" not in notice_html
    assert "Live Voice AI" in notice_html

    # Zero innerHTML usage (prevents ev.url XSS)
    assert "innerHTML" not in js, "tenant_voice_test.js must not use innerHTML"

    # Language & direction disabled on call start and re-enabled on cleanup
    assert "langSelect()" in js
    assert "dirSelect()" in js
    assert "setCallInputsDisabled(true)" in js
    assert "setCallInputsDisabled(false)" in js

    # Inline Blob AudioWorklet + ScriptProcessor fallback present
    assert "AudioWorkletProcessor" in js
    assert "audioWorklet.addModule" in js
    assert "createScriptProcessor" in js


def test_fractional_resampler_and_chunker_rates() -> None:
    js_path_json = json.dumps(str(JS_PATH))
    res = _run_node_json(f"""
const mod = require({js_path_json});

function runRate(inputRate, callbackSize, totalInputSamples, freqHz) {{
  const state = {{}};
  const chunker = mod.createPcm16Chunker({{ chunkSamples: 1600 }});
  let totalOutSamples = 0;
  const chunkSizes = [];
  let offset = 0;
  while (offset < totalInputSamples) {{
    const len = Math.min(callbackSize, totalInputSamples - offset);
    const buf = new Float32Array(len);
    for (let i = 0; i < len; i += 1) {{
      const t = (offset + i) / inputRate;
      buf[i] = 0.5 * Math.sin(2 * Math.PI * freqHz * t);
    }}
    const ab = mod.downsampleTo16kPcm(buf, inputRate, state);
    totalOutSamples += ab.byteLength / 2;
    const pushed = chunker.push(buf, inputRate);
    for (const c of pushed.chunks) chunkSizes.push(c.byteLength);
    offset += len;
  }}
  const rem = chunker.flush();
  return {{ totalOutSamples, chunkSizes, remBytes: rem.map(c => c.byteLength) }};
}}

// DC preservation check at 44.1kHz -> 16kHz across callbacks
const dcState = {{}};
let dcSamples = [];
for (let k = 0; k < 10; k += 1) {{
  const block = new Float32Array(2048).fill(0.5);
  const ab = mod.downsampleTo16kPcm(block, 44100, dcState);
  dcSamples.push(...new Int16Array(ab));
}}

// 440Hz sine zero-crossing / frequency verification after 44.1kHz -> 16kHz resampling
const sineState = {{}};
let sineOut = [];
for (let k = 0; k < 22; k += 1) {{
  const block = new Float32Array(2048);
  for (let i = 0; i < block.length; i += 1) {{
    const idx = k * 2048 + i;
    block[i] = 0.6 * Math.sin(2 * Math.PI * 440 * (idx / 44100));
  }}
  const ab = mod.downsampleTo16kPcm(block, 44100, sineState);
  sineOut.push(...new Int16Array(ab));
}}
let zeroCrossings = 0;
for (let i = 1; i < sineOut.length; i += 1) {{
  if (sineOut[i - 1] < 0 && sineOut[i] >= 0) zeroCrossings += 1;
}}
const estFreq = zeroCrossings / (sineOut.length / 16000);

console.log(JSON.stringify({{
  r44: runRate(44100, 2048, 44100, 440),
  r48_worklet: runRate(48000, 128, 48000, 440),
  r48_script: runRate(48000, 2048, 48000, 440),
  r8: runRate(8000, 800, 8000, 440),
  dcMin: Math.min(...dcSamples),
  dcMax: Math.max(...dcSamples),
  estFreq,
}}));
""")
    # Exact 1-second sample counts (within <= 2 samples edge rounding)
    assert abs(res["r44"]["totalOutSamples"] - 16000) <= 1
    assert abs(res["r48_worklet"]["totalOutSamples"] - 16000) <= 1
    assert abs(res["r48_script"]["totalOutSamples"] - 16000) <= 1
    assert abs(res["r8"]["totalOutSamples"] - 16000) <= 2

    # Normalized chunk sizes: 3200 bytes (1600 samples = 100ms @ 16kHz, inside 80-128ms / 2560-4096B)
    for key in ("r44", "r48_worklet", "r48_script", "r8"):
        sizes = res[key]["chunkSizes"]
        assert len(sizes) >= 9
        assert all(2560 <= s <= 4096 for s in sizes), f"Unexpected chunk sizes for {key}: {sizes}"

    # DC signal 0.5 -> ~16384 without distortion/droop
    assert 16300 <= res["dcMin"] <= 16400
    assert 16300 <= res["dcMax"] <= 16400

    # Sine frequency preserved around 440Hz
    assert 435.0 <= res["estFreq"] <= 445.0


def test_odd_byte_playback_guard_audiocontext_fallback_and_xss_sanitizer() -> None:
    js_path_json = json.dumps(str(JS_PATH))
    res = _run_node_json(f"""
const mod = require({js_path_json});

const odd1 = mod.sanitizeEvenPcm16Buffer(new ArrayBuffer(1));
const odd5 = mod.sanitizeEvenPcm16Buffer(new ArrayBuffer(5));
const oddView = mod.sanitizeEvenPcm16Buffer(new Uint8Array(new ArrayBuffer(10), 1, 7));

let fallbackCalled = false;
function MockAudioContext(opts) {{
  if (opts && opts.sampleRate === 24000) {{
    throw new Error('NotSupportedError');
  }}
  fallbackCalled = true;
  this.sampleRate = 48000;
}}
const ctx = mod.createPlaybackContext(MockAudioContext);

console.log(JSON.stringify({{
  odd1Len: odd1.length,
  odd5Len: odd5.length,
  oddViewLen: oddView.length,
  fallbackCalled,
  ctxSampleRate: ctx.sampleRate,
  urls: {{
    js: mod.sanitizeScheduleUrl('javascript:alert(1)'),
    data: mod.sanitizeScheduleUrl('data:text/html,<script>alert(1)</script>'),
    protoRel: mod.sanitizeScheduleUrl('//evil.com/phish'),
    httpsOk: mod.sanitizeScheduleUrl('https://example.com/schedule/abc?x=1'),
    relOk: mod.sanitizeScheduleUrl('/t/apex/schedule/abc'),
  }},
}}));
""")
    assert res["odd1Len"] == 0
    assert res["odd5Len"] == 2
    assert res["oddViewLen"] == 3
    assert res["fallbackCalled"] is True
    assert res["ctxSampleRate"] == 48000
    assert res["urls"]["js"] == ""
    assert res["urls"]["data"] == ""
    assert res["urls"]["protoRel"] == ""
    assert res["urls"]["httpsOk"] == "https://example.com/schedule/abc?x=1"
    assert res["urls"]["relOk"] == "/t/apex/schedule/abc"


def test_controller_gating_mic_errors_hands_free_interrupt_and_playback_sync() -> None:
    js_path_json = json.dumps(str(JS_PATH))
    res = _run_node_json(f"""
const mod = require({js_path_json});

function makeHarness(handsFreeInitial = true) {{
  const sent = [];
  let statusLog = [];
  let statePill = '';
  let listenLabel = '';
  let flushCount = 0;
  let stopErrors = [];
  let handsFree = handsFreeInitial;
  const ctrl = mod.createVoiceCallController({{
    sendJson: (p) => sent.push(p),
    flushAudio: () => {{ flushCount += 1; }},
    setStatus: (msg, kind) => statusLog.push({{ msg, kind }}),
    setStatePill: (p) => {{ statePill = p; }},
    setListenLabel: (l) => {{ listenLabel = l; }},
    getHandsFree: () => handsFree,
    onStopCall: (err) => stopErrors.push(err),
  }});
  return {{
    ctrl,
    sent,
    statusLog,
    getStatePill: () => statePill,
    getListenLabel: () => listenLabel,
    getFlushCount: () => flushCount,
    stopErrors,
    setHandsFree: (v) => {{ handsFree = v; }},
  }};
}}

// 1. Mic error must NOT be masked by ready or playback drain
const h1 = makeHarness(true);
h1.ctrl.startCall('c1', {{ micReady: false, micError: 'Microphone permission denied — allow mic access.' }});
const preReadyCanStream = h1.ctrl.canStreamMicAudio();
h1.ctrl.handleWsEvent({{ type: 'ready', provider: 'ollama' }});
const statusAfterReady = h1.statusLog[h1.statusLog.length - 1];
h1.ctrl.handlePlaybackStarted();
h1.ctrl.handlePlaybackDrained();
const statusAfterDrain = h1.statusLog[h1.statusLog.length - 1];

// 2. Gating before ready + lastWsError cleared on ready
const h2 = makeHarness(true);
h2.ctrl.startCall('c2', {{ micReady: true, micError: '' }});
const canBeforeReady = h2.ctrl.canStreamMicAudio();
h2.ctrl.handleWsError('WebSocket connection failed.');
const errBeforeReady = h2.ctrl.state.lastWsError;
h2.ctrl.handleWsClose(1, false); // should retry, not end
h2.ctrl.handleWsEvent({{ type: 'ready', provider: 'ollama' }});
const errAfterReady = h2.ctrl.state.lastWsError;
const canAfterReady = h2.ctrl.canStreamMicAudio();
h2.ctrl.handleWsClose(2, true); // closes cleanly with ''

// 3. Hands-free UNCHECKED: auto-mute after turn_complete + playback finishes until #voiceListen clicked
const h3 = makeHarness(false);
h3.ctrl.startCall('c3', {{ micReady: true, micError: '' }});
h3.ctrl.handleWsEvent({{ type: 'ready' }});
h3.ctrl.handlePlaybackStarted();
h3.ctrl.handleWsEvent({{ type: 'turn_complete' }});
const mutedBeforeDrain = h3.ctrl.state.micMuted;
h3.ctrl.handlePlaybackDrained();
const mutedAfterDrain = h3.ctrl.state.micMuted;
const canStreamWhilePaused = h3.ctrl.canStreamMicAudio();
const labelWhilePaused = h3.getListenLabel();
h3.ctrl.handleListenClick();
const mutedAfterClick = h3.ctrl.state.micMuted;
const canStreamAfterClick = h3.ctrl.canStreamMicAudio();

// 4. Hands-free CHECKED: stays unmuted across turns
const h4 = makeHarness(true);
h4.ctrl.startCall('c4', {{ micReady: true, micError: '' }});
h4.ctrl.handleWsEvent({{ type: 'ready' }});
h4.ctrl.handlePlaybackStarted();
h4.ctrl.handleWsEvent({{ type: 'turn_complete' }});
h4.ctrl.handlePlaybackDrained();
const mutedHandsFree = h4.ctrl.state.micMuted;
const canStreamHandsFree = h4.ctrl.canStreamMicAudio();

// 5. Clicking #voiceListen during aiSpeaking flushes playback AND sends interrupt
const h5 = makeHarness(true);
h5.ctrl.startCall('c5', {{ micReady: true, micError: '' }});
h5.ctrl.handleWsEvent({{ type: 'ready' }});
h5.ctrl.handlePlaybackStarted();
h5.ctrl.handleListenClick();

console.log(JSON.stringify({{
  t1: {{
    preReadyCanStream,
    canStreamAfterReady: h1.ctrl.canStreamMicAudio(),
    statusAfterReady,
    statusAfterDrain,
  }},
  t2: {{
    canBeforeReady,
    errBeforeReady,
    errAfterReady,
    canAfterReady,
    stopErrors: h2.stopErrors,
  }},
  t3: {{
    mutedBeforeDrain,
    mutedAfterDrain,
    canStreamWhilePaused,
    labelWhilePaused,
    mutedAfterClick,
    canStreamAfterClick,
    sent: h3.sent,
  }},
  t4: {{
    mutedHandsFree,
    canStreamHandsFree,
  }},
  t5: {{
    flushCount: h5.getFlushCount(),
    aiSpeakingAfter: h5.ctrl.state.aiSpeaking,
    sent: h5.sent,
  }},
}}));
""")
    # t1 assertions
    assert res["t1"]["preReadyCanStream"] is False
    assert res["t1"]["canStreamAfterReady"] is False
    assert "permission denied" in res["t1"]["statusAfterReady"]["msg"].lower()
    assert res["t1"]["statusAfterReady"]["kind"] == "error"
    assert "permission denied" in res["t1"]["statusAfterDrain"]["msg"].lower()
    assert res["t1"]["statusAfterDrain"]["kind"] == "error"

    # t2 assertions
    assert res["t2"]["canBeforeReady"] is False
    assert res["t2"]["errBeforeReady"] != ""
    assert res["t2"]["errAfterReady"] == ""
    assert res["t2"]["canAfterReady"] is True
    assert res["t2"]["stopErrors"] == [""]

    # t3 assertions (push-to-talk)
    assert res["t3"]["mutedBeforeDrain"] is False
    assert res["t3"]["mutedAfterDrain"] is True
    assert res["t3"]["canStreamWhilePaused"] is False
    assert res["t3"]["labelWhilePaused"] == "Start speaking"
    assert res["t3"]["mutedAfterClick"] is False
    assert res["t3"]["canStreamAfterClick"] is True
    assert res["t3"]["sent"] == [
        {"type": "playback", "speaking": True},
        {"type": "playback", "speaking": False},
    ]

    # t4 assertions (hands-free)
    assert res["t4"]["mutedHandsFree"] is False
    assert res["t4"]["canStreamHandsFree"] is True

    # t5 assertions (listen button interrupt)
    assert res["t5"]["flushCount"] == 1
    assert res["t5"]["aiSpeakingAfter"] is False
    assert res["t5"]["sent"] == [
        {"type": "playback", "speaking": True},
        {"type": "playback", "speaking": False},
        {"type": "interrupt"},
    ]


def test_playback_generation_ignores_stale_onended_after_flush() -> None:
    js = JS_PATH.read_text(encoding="utf-8")
    assert "playbackGeneration" in js

    js_path_json = json.dumps(str(JS_PATH))
    res = _run_node_json(f"""
const fs = require('fs');
const vm = require('vm');
const jsCode = fs.readFileSync({js_path_json}, 'utf8');
const listeners = {{}};
const els = {{}};
const makeEl = (id) => ({{
  id, disabled: false, hidden: false, checked: true,
  value: id === '#voiceCustomerName' ? 'Ali' : (id === '#voiceDirection' ? 'INBOUND' : 'en-US'),
  textContent: '', className: '',
  addEventListener: (ev, fn) => {{ listeners[id + ':' + ev] = fn; }},
  querySelector: () => null, append: () => {{}},
}});
const getEl = (sel) => (els[sel] || (els[sel] = makeEl(sel)));
const timers = [];
const wsInstances = [];
const sources = [];
class FakeWebSocket {{
  static OPEN = 1; static CLOSED = 3; static CLOSING = 2;
  constructor(url) {{ this.url = url; this.readyState = FakeWebSocket.OPEN; this.sent = []; wsInstances.push(this); }}
  send(data) {{ this.sent.push(data); }}
  close() {{ this.readyState = FakeWebSocket.CLOSED; if (this.onclose) this.onclose(); }}
}}
class FakeAudioContext {{
  constructor() {{ this.state = 'running'; this.currentTime = 0; this.destination = {{}}; }}
  resume() {{ return Promise.resolve(); }}
  createBuffer(_c, len, _sr) {{ return {{ duration: len / 24000, getChannelData: () => new Float32Array(len) }}; }}
  createBufferSource() {{
    const s = {{ connect: () => {{}}, start: () => {{}}, stop: () => {{}}, onended: null }};
    sources.push(s);
    return s;
  }}
  close() {{ return Promise.resolve(); }}
}}
const sandbox = {{
  console, encodeURIComponent, JSON, Math, Date, Number, Boolean, String, Array,
  Float32Array, Int16Array, ArrayBuffer, URL, FormData: class FormData {{}}, Blob: undefined,
  WebSocket: FakeWebSocket,
  AudioContext: FakeAudioContext,
  location: {{ protocol: 'https:', host: 'example.com', origin: 'https://example.com' }},
  navigator: {{ mediaDevices: null }},
  fetch: async () => ({{ ok: true, json: async () => ({{ call_id: 'c1', direction: 'INBOUND', customer_name: 'Ali' }}) }}),
  setTimeout: (fn, ms) => {{ const id = timers.length + 1; timers.push({{ id, fn, ms, cleared: false }}); return id; }},
  clearTimeout: (id) => {{ const t = timers.find(x => x.id === id); if (t) t.cleared = true; }},
  document: {{ body: {{ dataset: {{ tenantSlug: 'apex', localBrainReady: 'true' }} }}, querySelector: getEl, createElement: () => makeEl('dyn') }},
  window: {{}},
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.runInNewContext(jsCode, sandbox);
(async () => {{
  await listeners['#voiceStart:click']();
  const ws = wsInstances[0];
  ws.onmessage({{ data: JSON.stringify({{ type: 'ready' }}) }});
  // Queue a 24kHz audio chunk, capture its onended before flush, then interrupt via interrupted event
  ws.onmessage({{ data: new ArrayBuffer(960) }});
  const staleOnEnded = sources[0].onended;
  ws.onmessage({{ data: JSON.stringify({{ type: 'interrupted' }}) }});
  // Simulate async Web Audio firing stale onended after stop()
  if (staleOnEnded) staleOnEnded();
  const idleTimers = timers.filter(t => t.ms === 220 && !t.cleared);
  console.log(JSON.stringify({{ idleTimerCount: idleTimers.length }}));
}})();
""")
    assert res["idleTimerCount"] == 0, "Stale onended scheduled idle timer after playback flush"

