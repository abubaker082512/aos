((root) => {
  'use strict';

  const TARGET_INPUT_RATE = 16000;
  const OUTPUT_SAMPLE_RATE = 24000;
  const DEFAULT_CHUNK_SAMPLES = 1600; // 100ms @ 16kHz (3200 bytes)

  function calculateRms(float32) {
    if (!float32 || !float32.length) return 0;
    let sum = 0;
    for (let i = 0; i < float32.length; i += 1) {
      const s = float32[i];
      sum += s * s;
    }
    return Math.sqrt(sum / float32.length);
  }

  function floatToInt16Sample(sample) {
    const clamped = Math.max(-1, Math.min(1, sample));
    return clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff);
  }

  /**
   * Resample mono Float32 PCM at `inputRate` Hz into signed 16-bit LE PCM @ 16kHz.
   * When `state` is provided, fractional phase and tail samples are carried across
   * callbacks for exact sample-rate conversion (e.g. 44.1kHz, 48kHz, 8kHz -> 16kHz).
   */
  function downsampleTo16kPcm(float32, inputRate, state) {
    if (!float32 || !float32.length || !inputRate || inputRate <= 0) {
      return new ArrayBuffer(0);
    }

    const useCarry = Boolean(state && typeof state === 'object');
    if (useCarry && state.lastInputRate && state.lastInputRate !== inputRate) {
      state.carry = null;
      state.pos = 0;
    }
    if (useCarry) {
      state.lastInputRate = inputRate;
    }

    const prevCarry = useCarry && state.carry && state.carry.length ? state.carry : null;
    let buf;
    if (prevCarry) {
      buf = new Float32Array(prevCarry.length + float32.length);
      buf.set(prevCarry, 0);
      buf.set(float32, prevCarry.length);
    } else {
      buf = float32;
    }

    const step = inputRate / TARGET_INPUT_RATE;
    let pos = useCarry && typeof state.pos === 'number' ? state.pos : 0;
    const out = [];

    if (step === 1) {
      for (let i = 0; i < buf.length; i += 1) {
        out.push(floatToInt16Sample(buf[i]));
      }
      if (useCarry) {
        state.carry = new Float32Array(0);
        state.pos = 0;
      }
    } else if (step < 1) {
      // Upsampling (e.g., 8kHz -> 16kHz): linear interpolation across adjacent samples
      const limit = useCarry ? buf.length - 1 : buf.length;
      while (useCarry ? (Math.floor(pos) + 1 < buf.length) : (pos < limit)) {
        const i0 = Math.floor(pos);
        const frac = pos - i0;
        const i1 = Math.min(buf.length - 1, i0 + 1);
        const sample = buf[i0] * (1 - frac) + buf[i1] * frac;
        out.push(floatToInt16Sample(sample));
        pos += step;
      }
      if (useCarry) {
        const consumed = Math.floor(pos);
        state.carry = buf.slice(consumed);
        state.pos = pos - consumed;
      }
    } else {
      // Downsampling (e.g., 44.1kHz -> 16kHz, 48kHz -> 16kHz): fractional box integration
      while (pos + step <= buf.length) {
        const start = pos;
        const end = pos + step;
        const iStart = Math.floor(start);
        const iEnd = Math.floor(end);
        let sum = buf[iStart] * ((iStart + 1) - start);
        for (let j = iStart + 1; j < iEnd; j += 1) {
          sum += buf[j];
        }
        if (end > iEnd && iEnd < buf.length) {
          sum += buf[iEnd] * (end - iEnd);
        }
        out.push(floatToInt16Sample(sum / step));
        pos = end;
      }
      if (useCarry) {
        const consumed = Math.floor(pos);
        state.carry = buf.slice(consumed);
        state.pos = pos - consumed;
      } else if (out.length === 0 && buf.length > 0) {
        let sum = 0;
        for (let j = 0; j < buf.length; j += 1) sum += buf[j];
        out.push(floatToInt16Sample(sum / buf.length));
      }
    }

    const pcm = new Int16Array(out.length);
    for (let i = 0; i < out.length; i += 1) {
      pcm[i] = out[i];
    }
    return pcm.buffer;
  }

  /**
   * Stateful resampler + chunker that carries fractional samples across callbacks
   * and emits normalized ~100ms (1600-sample / 3200-byte) 16kHz PCM16 ArrayBuffers.
   */
  function createPcm16Chunker(options = {}) {
    const chunkSamples = Number(options.chunkSamples) > 0 ? Number(options.chunkSamples) : DEFAULT_CHUNK_SAMPLES;
    const resampleState = { carry: null, pos: 0, lastInputRate: 0 };
    let pending = new Int16Array(0);

    function appendSamples(newInt16) {
      if (!newInt16.length) return;
      const merged = new Int16Array(pending.length + newInt16.length);
      merged.set(pending, 0);
      merged.set(newInt16, pending.length);
      pending = merged;
    }

    return {
      push(float32, inputRate) {
        const rms = calculateRms(float32);
        const ab = downsampleTo16kPcm(float32, inputRate, resampleState);
        if (ab.byteLength > 0) {
          appendSamples(new Int16Array(ab));
        }
        const chunks = [];
        while (pending.length >= chunkSamples) {
          const slice = pending.slice(0, chunkSamples);
          pending = pending.slice(chunkSamples);
          chunks.push(slice.buffer);
        }
        return { chunks, rms };
      },
      flush() {
        const chunks = [];
        while (pending.length >= chunkSamples) {
          const slice = pending.slice(0, chunkSamples);
          pending = pending.slice(chunkSamples);
          chunks.push(slice.buffer);
        }
        if (pending.length > 0) {
          chunks.push(pending.slice().buffer);
          pending = new Int16Array(0);
        }
        return chunks;
      },
      reset() {
        resampleState.carry = null;
        resampleState.pos = 0;
        resampleState.lastInputRate = 0;
        pending = new Int16Array(0);
      },
      pendingSamples() {
        return pending.length;
      },
    };
  }

  /**
   * Safely construct an Int16Array view from arbitrary ArrayBuffer/ArrayBufferView,
   * truncating any trailing odd byte so RangeError cannot crash ws.onmessage.
   */
  function sanitizeEvenPcm16Buffer(data) {
    if (!data) return new Int16Array(0);
    let buffer = null;
    let byteOffset = 0;
    let byteLength = 0;

    if (data instanceof ArrayBuffer) {
      buffer = data;
      byteOffset = 0;
      byteLength = data.byteLength;
    } else if (ArrayBuffer.isView(data) && data.buffer instanceof ArrayBuffer) {
      buffer = data.buffer;
      byteOffset = data.byteOffset;
      byteLength = data.byteLength;
    } else {
      return new Int16Array(0);
    }

    const evenBytes = byteLength - (byteLength % 2);
    if (evenBytes <= 0) return new Int16Array(0);

    if (byteOffset % 2 === 0) {
      return new Int16Array(buffer, byteOffset, evenBytes / 2);
    }
    const aligned = buffer.slice(byteOffset, byteOffset + evenBytes);
    return new Int16Array(aligned, 0, evenBytes / 2);
  }

  function createPlaybackContext(AudioContextCtor) {
    if (typeof AudioContextCtor !== 'function') {
      throw new Error('AudioContext is not supported in this browser.');
    }
    try {
      return new AudioContextCtor({ sampleRate: OUTPUT_SAMPLE_RATE });
    } catch (_) {
      return new AudioContextCtor();
    }
  }

  function sanitizeScheduleUrl(rawUrl, baseOrigin = 'https://localhost') {
    if (typeof rawUrl !== 'string') return '';
    const trimmed = rawUrl.trim();
    if (!trimmed) return '';
    if (trimmed.startsWith('//')) return '';
    if (trimmed.startsWith('/')) return trimmed;
    try {
      const parsed = new URL(trimmed, baseOrigin || 'https://localhost');
      if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
        return parsed.href;
      }
      return '';
    } catch (_) {
      return '';
    }
  }

  function formatMicError(err) {
    const name = err && err.name ? String(err.name) : '';
    if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
      return 'Microphone permission denied — allow mic access in your browser or use text input below.';
    }
    if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
      return 'No microphone detected — connect a mic or use text input below.';
    }
    if (name === 'NotReadableError' || name === 'TrackStartError') {
      return 'Microphone is in use by another app — text input still works.';
    }
    return 'Microphone blocked or unavailable — text input still works.';
  }

  /**
   * Pure state controller shared by browser DOM and Node unit tests.
   */
  function createVoiceCallController(deps = {}) {
    const sendJson = deps.sendJson || (() => {});
    const flushAudio = deps.flushAudio || (() => {});
    const setStatus = deps.setStatus || (() => {});
    const setStatePill = deps.setStatePill || (() => {});
    const setListenLabel = deps.setListenLabel || (() => {});
    const getHandsFree = deps.getHandsFree || (() => true);
    const onScheduleLink = deps.onScheduleLink || (() => {});
    const onUserTranscript = deps.onUserTranscript || (() => {});
    const onAiTranscript = deps.onAiTranscript || (() => {});
    const onTurnReset = deps.onTurnReset || (() => {});
    const onResetMicBuffer = deps.onResetMicBuffer || (() => {});
    const onStopCall = deps.onStopCall || (() => {});

    const state = {
      callId: null,
      wsReady: false,
      micReady: false,
      micError: '',
      micMuted: false,
      aiSpeaking: false,
      playbackSpeakingNotified: false,
      pendingAutoMuteAfterTurn: false,
      lastWsError: '',
    };

    function currentIdleListenLabel() {
      if (!state.micMuted) return 'Mute mic';
      return getHandsFree() ? 'Unmute mic' : 'Start speaking';
    }

    function applyIdleListeningStatus() {
      if (!state.micReady && state.micError) {
        setStatePill('Text only');
        setStatus(state.micError, 'error');
        return;
      }
      setStatePill(state.micMuted ? 'Muted' : 'Listening');
      setListenLabel(currentIdleListenLabel());
      setStatus(
        state.micMuted ? 'Microphone muted.' : 'Listening… speak naturally!',
        state.micMuted ? '' : 'working',
      );
    }

    function notifyPlaybackSpeaking(speaking) {
      const next = Boolean(speaking);
      if (state.playbackSpeakingNotified === next) return;
      state.playbackSpeakingNotified = next;
      sendJson({ type: 'playback', speaking: next });
    }

    function canStreamMicAudio() {
      return Boolean(state.callId && state.wsReady && state.micReady && !state.micMuted);
    }

    function startCall(callId, { micReady, micError } = {}) {
      state.callId = callId || null;
      state.wsReady = false;
      state.micReady = Boolean(micReady);
      state.micError = micError ? String(micError) : '';
      state.micMuted = false;
      state.aiSpeaking = false;
      state.playbackSpeakingNotified = false;
      state.pendingAutoMuteAfterTurn = false;
      state.lastWsError = '';
      setListenLabel('Mute mic');
    }

    function handlePlaybackStarted() {
      state.aiSpeaking = true;
      setStatePill('Speaking');
      setStatus('AgentOS is speaking… (speak anytime to interrupt)', 'success');
      notifyPlaybackSpeaking(true);
    }

    function handlePlaybackDrained() {
      if (!state.callId) return;
      state.aiSpeaking = false;
      notifyPlaybackSpeaking(false);

      if (!state.micReady && state.micError) {
        state.pendingAutoMuteAfterTurn = false;
        setStatePill('Text only');
        setStatus(state.micError, 'error');
        return;
      }

      if (!getHandsFree() && state.pendingAutoMuteAfterTurn) {
        state.pendingAutoMuteAfterTurn = false;
        state.micMuted = true;
        onResetMicBuffer();
        setStatePill('Muted');
        setListenLabel('Start speaking');
        setStatus('Turn complete — click "Start speaking" for your next turn.', '');
        return;
      }

      applyIdleListeningStatus();
    }

    function handlePlaybackFlushed(notifyServer = true) {
      flushAudio();
      state.aiSpeaking = false;
      if (notifyServer) {
        notifyPlaybackSpeaking(false);
      } else {
        state.playbackSpeakingNotified = false;
      }
    }

    function handleWsError(message = 'WebSocket connection failed. Check HTTPS / network or Cloudflare tunnel.') {
      state.lastWsError = message;
      setStatus(message, 'error');
    }

    function handleWsEvent(ev) {
      if (!ev || typeof ev !== 'object') return;

      if (ev.type === 'ready') {
        state.wsReady = true;
        state.lastWsError = '';
        if (!state.micReady && state.micError) {
          setStatePill('Text only');
          setStatus(state.micError, 'error');
        } else {
          setStatePill('Connected');
          setStatus('Connected to Live Voice AI! AI is greeting you now…', 'success');
        }
        return;
      }

      if (ev.type === 'user_transcript') {
        onUserTranscript(ev.text || '');
        return;
      }

      if (ev.type === 'ai_transcript') {
        onAiTranscript(ev.text || '');
        return;
      }

      if (ev.type === 'interrupted') {
        handlePlaybackFlushed(true);
        state.pendingAutoMuteAfterTurn = false;
        onTurnReset({ ai: true, user: false });
        if (!state.micReady && state.micError) {
          setStatePill('Text only');
          setStatus(state.micError, 'error');
        } else {
          state.micMuted = false;
          setListenLabel('Mute mic');
          setStatePill('Listening');
          setStatus('Interrupted — listening to you…', 'working');
        }
        return;
      }

      if (ev.type === 'tool_call') {
        setStatus(`Checking live CRM (${ev.name || 'lookup'})…`, 'working');
        return;
      }

      if (ev.type === 'schedule_link' && ev.url) {
        onScheduleLink(ev.url);
        return;
      }

      if (ev.type === 'turn_complete') {
        onTurnReset({ ai: true, user: true });
        if (!getHandsFree() && state.micReady) {
          if (state.aiSpeaking) {
            state.pendingAutoMuteAfterTurn = true;
          } else {
            state.pendingAutoMuteAfterTurn = false;
            state.micMuted = true;
            onResetMicBuffer();
            setStatePill('Muted');
            setListenLabel('Start speaking');
            setStatus('Turn complete — click "Start speaking" for your next turn.', '');
          }
        }
        return;
      }

      if (ev.type === 'error') {
        state.lastWsError = ev.message || 'Voice stream error.';
        setStatus(state.lastWsError, 'error');
      }
    }

    function handleListenClick() {
      if (!state.callId) return;
      if (state.aiSpeaking) {
        handlePlaybackFlushed(true);
        sendJson({ type: 'interrupt' });
        state.pendingAutoMuteAfterTurn = false;
        if (state.micReady) {
          state.micMuted = false;
          onResetMicBuffer();
          setListenLabel('Mute mic');
          setStatePill('Listening');
          setStatus('Interrupted — listening to you…', 'working');
        } else {
          setStatePill('Text only');
          setStatus(state.micError || 'Interrupted.', state.micError ? 'error' : 'working');
        }
        return;
      }

      if (!state.micReady) return;
      state.micMuted = !state.micMuted;
      state.pendingAutoMuteAfterTurn = false;
      if (state.micMuted) onResetMicBuffer();
      applyIdleListeningStatus();
    }

    function handleTextSubmit(msg) {
      const clean = typeof msg === 'string' ? msg.trim() : '';
      if (!clean || !state.callId) return false;
      handlePlaybackFlushed(true);
      state.pendingAutoMuteAfterTurn = false;
      sendJson({ type: 'text', text: clean });
      return true;
    }

    function handleWsClose(attempt, isReady) {
      state.wsReady = false;
      if (!isReady && attempt < 2 && state.callId) {
        setStatus('Reconnecting voice stream…', 'working');
        return 'retry';
      }
      if (state.callId) {
        onStopCall(state.lastWsError);
        return 'ended';
      }
      return 'ignored';
    }

    function endCall() {
      state.callId = null;
      state.wsReady = false;
      state.micReady = false;
      state.micError = '';
      state.micMuted = false;
      state.aiSpeaking = false;
      state.playbackSpeakingNotified = false;
      state.pendingAutoMuteAfterTurn = false;
      state.lastWsError = '';
    }

    return {
      state,
      canStreamMicAudio,
      startCall,
      handlePlaybackStarted,
      handlePlaybackDrained,
      handlePlaybackFlushed,
      handleWsError,
      handleWsEvent,
      handleListenClick,
      handleTextSubmit,
      handleWsClose,
      endCall,
    };
  }

  const exportsObj = {
    TARGET_INPUT_RATE,
    OUTPUT_SAMPLE_RATE,
    DEFAULT_CHUNK_SAMPLES,
    calculateRms,
    downsampleTo16kPcm,
    createPcm16Chunker,
    sanitizeEvenPcm16Buffer,
    createPlaybackContext,
    sanitizeScheduleUrl,
    formatMicError,
    createVoiceCallController,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = exportsObj;
  }
  if (root && typeof root === 'object') {
    root.__agentosVoiceTest = exportsObj;
  }

  // Only bind DOM UI when running inside a browser document
  if (typeof document === 'undefined' || typeof window === 'undefined') {
    return;
  }

  const slug = document.body.dataset.tenantSlug;
  const $ = (s) => document.querySelector(s);
  const startButton = $('#voiceStart');
  const listenButton = $('#voiceListen');
  const stopButton = $('#voiceStop');
  const status = $('#voiceStatus');
  const transcript = $('#voiceTranscript');
  const statePill = $('#voiceSessionState');
  const textForm = $('#voiceTextForm');
  const textInput = $('#voiceTextInput');
  const browserNote = $('#voiceBrowserNote');
  const dirSelect = () => $('#voiceDirection');
  const langSelect = () => $('#voiceLanguage');
  const handsFreeToggle = () => $('#voiceLiveHandsFree');

  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  const canRecord = Boolean(navigator.mediaDevices?.getUserMedia && AudioContextClass);
  const localBrainReady = document.body.dataset.localBrainReady === 'true';
  const idleBrowserNote = canRecord
    ? 'Real-time Live Voice Audio ready! Speak naturally—even interrupt the AI mid-sentence.'
    : 'Microphone capture requires HTTPS in Chrome, Edge, or Safari. Text box remains available.';

  let ws = null;
  let mediaStream = null;
  let audioContext = null;
  let audioSource = null;
  let captureNode = null;
  let captureMode = 'ScriptProcessor';
  let silentGainNode = null;
  let lastMeterUpdateAt = 0;

  // Streaming 24kHz PCM playback queue
  let playCtx = null;
  let nextPlayTime = 0;
  let activeSources = [];
  let speechIdleTimer = null;
  let playbackGeneration = 0;

  // Streaming live transcript bubbles
  let liveUserBubble = null;
  let liveAiBubble = null;

  const pcmChunker = createPcm16Chunker({ chunkSamples: DEFAULT_CHUNK_SAMPLES });

  const localNote = $('#voiceLocalStatus');
  if (localNote) localNote.hidden = true;
  if (browserNote) browserNote.textContent = idleBrowserNote;
  if (textForm) textForm.hidden = false;

  function setStatus(message, kind = '') {
    if (!status) return;
    status.textContent = message;
    status.className = `voice-test-status ${kind}`.trim();
  }

  function sendWsJson(payload) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify(payload));
      } catch (_) {}
    }
  }

  function stopBrowserPlaybackSources() {
    playbackGeneration += 1;
    clearTimeout(speechIdleTimer);
    speechIdleTimer = null;
    for (const src of activeSources) {
      try {
        src.onended = null;
        src.stop();
      } catch (_) {}
    }
    activeSources = [];
    if (playCtx) nextPlayTime = playCtx.currentTime;
  }

  function appendOrUpdateBubble(speaker, chunk, isUser) {
    if (!transcript) return;
    const empty = transcript.querySelector('.voice-test-empty');
    if (empty) empty.remove();

    let item = isUser ? liveUserBubble : liveAiBubble;
    if (!item) {
      item = document.createElement('li');
      item.className = `voice-test-message ${isUser ? 'customer' : 'assistant'}`;
      const label = document.createElement('strong');
      label.textContent = speaker;
      const body = document.createElement('p');
      body.textContent = '';
      item.append(label, body);
      transcript.append(item);
      if (isUser) liveUserBubble = item;
      else liveAiBubble = item;
    }
    const p = item.querySelector('p');
    p.textContent += chunk;
    transcript.scrollTop = transcript.scrollHeight;
  }

  function appendScheduleLinkCard(rawUrl) {
    if (!transcript) return;
    const safeUrl = sanitizeScheduleUrl(rawUrl, window.location?.origin || 'https://localhost');
    if (!safeUrl) return;
    const empty = transcript.querySelector('.voice-test-empty');
    if (empty) empty.remove();

    const card = document.createElement('li');
    card.className = 'voice-test-message assistant';
    const title = document.createElement('strong');
    title.textContent = 'Viewing Schedule Link';
    const p = document.createElement('p');
    const link = document.createElement('a');
    link.href = safeUrl;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.style.color = '#0b5cab';
    link.style.fontWeight = '700';
    link.style.textDecoration = 'underline';
    link.textContent = safeUrl;
    p.append(link);
    card.append(title, p);
    transcript.append(card);
    transcript.scrollTop = transcript.scrollHeight;
  }

  const controller = createVoiceCallController({
    sendJson: sendWsJson,
    flushAudio: stopBrowserPlaybackSources,
    setStatus,
    setStatePill: (text) => { if (statePill) statePill.textContent = text; },
    setListenLabel: (text) => { if (listenButton) listenButton.textContent = text; },
    getHandsFree: () => Boolean(handsFreeToggle()?.checked ?? true),
    onScheduleLink: appendScheduleLinkCard,
    onUserTranscript: (text) => {
      liveAiBubble = null;
      appendOrUpdateBubble('You', text, true);
    },
    onAiTranscript: (text) => {
      liveUserBubble = null;
      appendOrUpdateBubble('AgentOS', text, false);
    },
    onTurnReset: ({ ai, user }) => {
      if (user) liveUserBubble = null;
      if (ai) liveAiBubble = null;
    },
    onResetMicBuffer: () => pcmChunker.reset(),
    onStopCall: (errMsg) => { cleanupCall(true, errMsg); },
  });

  async function api(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (!(options.body instanceof FormData)) headers['Content-Type'] = 'application/json';
    const response = await fetch(`/t/${encodeURIComponent(slug)}/api/voice-test${path}`, {
      ...options,
      headers,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || 'The voice call request failed.');
    return data;
  }

  function enqueuePcm24k(arrayBuffer) {
    if (!playCtx) playCtx = createPlaybackContext(AudioContextClass);
    if (playCtx.state === 'suspended') playCtx.resume().catch(() => {});

    const int16 = sanitizeEvenPcm16Buffer(arrayBuffer);
    if (!int16.length) return;
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i += 1) {
      float32[i] = int16[i] / 32768.0;
    }

    const audioBuf = playCtx.createBuffer(1, float32.length, OUTPUT_SAMPLE_RATE);
    audioBuf.getChannelData(0).set(float32);

    const src = playCtx.createBufferSource();
    src.buffer = audioBuf;
    src.connect(playCtx.destination);

    const now = playCtx.currentTime;
    if (nextPlayTime < now + 0.08) nextPlayTime = now + 0.08;
    src.start(nextPlayTime);
    nextPlayTime += audioBuf.duration;

    const wasSpeaking = controller.state.aiSpeaking;
    const gen = playbackGeneration;
    activeSources.push(src);
    clearTimeout(speechIdleTimer);
    if (!wasSpeaking) {
      controller.handlePlaybackStarted();
    }

    src.onended = () => {
      if (gen !== playbackGeneration) return;
      activeSources = activeSources.filter((s) => s !== src);
      if (!activeSources.length) {
        clearTimeout(speechIdleTimer);
        speechIdleTimer = setTimeout(() => {
          if (gen === playbackGeneration && !activeSources.length && controller.state.callId) {
            controller.handlePlaybackDrained();
          }
        }, 220);
      }
    };
  }

  function updateMicActivityUi(rms) {
    if (!browserNote) return;
    const now = Date.now();
    if (now - lastMeterUpdateAt < 150) return;
    lastMeterUpdateAt = now;
    if (!controller.canStreamMicAudio()) return;
    const bars = Math.min(8, Math.max(0, Math.round(rms * 80)));
    const meter = '\u2588'.repeat(bars) + '\u2591'.repeat(8 - bars);
    browserNote.textContent = `Mic active (${captureMode}) · Level: ${meter}`;
  }

  function processMicAudioFrame(float32, inputRate) {
    if (!controller.canStreamMicAudio() || !ws || ws.readyState !== WebSocket.OPEN) {
      pcmChunker.reset();
      return;
    }
    const { chunks, rms } = pcmChunker.push(float32, inputRate);
    updateMicActivityUi(rms);
    for (let i = 0; i < chunks.length; i += 1) {
      if (ws && ws.readyState === WebSocket.OPEN && controller.canStreamMicAudio()) {
        ws.send(chunks[i]);
      }
    }
  }

  async function startMicStream() {
    if (!canRecord) return false;
    mediaStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    audioContext = new AudioContextClass();
    if (audioContext.state === 'suspended') await audioContext.resume();

    audioSource = audioContext.createMediaStreamSource(mediaStream);
    silentGainNode = audioContext.createGain();
    silentGainNode.gain.value = 0;
    pcmChunker.reset();

    const canUseWorklet = Boolean(
      audioContext.audioWorklet
      && typeof window.AudioWorkletNode === 'function'
      && typeof Blob !== 'undefined'
      && typeof URL !== 'undefined'
      && typeof URL.createObjectURL === 'function',
    );

    if (canUseWorklet) {
      try {
        const workletCode = [
          'class AgentOsMicProcessor extends AudioWorkletProcessor {',
          '  process(inputs) {',
          '    const input = inputs && inputs[0] && inputs[0][0];',
          '    if (input && input.length) {',
          '      const copy = new Float32Array(input.length);',
          '      copy.set(input);',
          '      this.port.postMessage(copy, [copy.buffer]);',
          '    }',
          '    return true;',
          '  }',
          '}',
          'registerProcessor("agentos-mic-processor", AgentOsMicProcessor);',
        ].join('\n');
        const blob = new Blob([workletCode], { type: 'application/javascript' });
        const workletUrl = URL.createObjectURL(blob);
        try {
          await audioContext.audioWorklet.addModule(workletUrl);
        } finally {
          URL.revokeObjectURL(workletUrl);
        }
        const workletNode = new window.AudioWorkletNode(audioContext, 'agentos-mic-processor', {
          numberOfInputs: 1,
          numberOfOutputs: 1,
          channelCount: 1,
        });
        workletNode.port.onmessage = (ev) => {
          if (ev.data && audioContext) {
            processMicAudioFrame(ev.data, audioContext.sampleRate);
          }
        };
        audioSource.connect(workletNode);
        workletNode.connect(silentGainNode);
        silentGainNode.connect(audioContext.destination);
        captureNode = workletNode;
        captureMode = 'AudioWorklet';
        return true;
      } catch (_) {
        // Fallback to ScriptProcessorNode below if AudioWorklet is blocked/unsupported
      }
    }

    const scriptNode = audioContext.createScriptProcessor(2048, 1, 1);
    scriptNode.onaudioprocess = (event) => {
      if (!audioContext) return;
      const input = event.inputBuffer.getChannelData(0);
      processMicAudioFrame(input, audioContext.sampleRate);
    };
    audioSource.connect(scriptNode);
    scriptNode.connect(silentGainNode);
    silentGainNode.connect(audioContext.destination);
    captureNode = scriptNode;
    captureMode = 'ScriptProcessor';
    return true;
  }

  async function teardownMedia() {
    controller.handlePlaybackFlushed(false);
    pcmChunker.reset();
    if (captureNode) {
      try {
        if (captureNode.port) captureNode.port.onmessage = null;
        if ('onaudioprocess' in captureNode) captureNode.onaudioprocess = null;
        captureNode.disconnect();
      } catch (_) {}
      captureNode = null;
    }
    if (silentGainNode) { try { silentGainNode.disconnect(); } catch (_) {} silentGainNode = null; }
    if (audioSource) { try { audioSource.disconnect(); } catch (_) {} audioSource = null; }
    if (mediaStream) { mediaStream.getTracks().forEach((t) => t.stop()); mediaStream = null; }
    if (audioContext) { try { await audioContext.close(); } catch (_) {} audioContext = null; }
    if (playCtx) { try { await playCtx.close(); } catch (_) {} playCtx = null; }
  }

  function setCallInputsDisabled(disabled) {
    if ($('#voiceCustomerName')) $('#voiceCustomerName').disabled = disabled;
    if ($('#voiceCustomerPhone')) $('#voiceCustomerPhone').disabled = disabled;
    if ($('#voiceCustomerEmail')) $('#voiceCustomerEmail').disabled = disabled;
    if (dirSelect()) dirSelect().disabled = disabled;
    if (langSelect()) langSelect().disabled = disabled;
  }

  async function cleanupCall(endRemote = true, errorMessage = '') {
    const finishedId = controller.state.callId;
    controller.endCall();
    liveUserBubble = null;
    liveAiBubble = null;
    if (ws) {
      try {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onclose = null;
        ws.onerror = null;
        ws.close();
      } catch (_) {}
      ws = null;
    }
    await teardownMedia();
    if (listenButton) {
      listenButton.disabled = true;
      listenButton.textContent = 'Start speaking';
    }
    if (stopButton) stopButton.disabled = true;
    if (startButton) {
      startButton.disabled = false;
      startButton.textContent = 'Start Live Voice Call';
    }
    setCallInputsDisabled(false);
    if (browserNote) browserNote.textContent = idleBrowserNote;
    if (endRemote && finishedId) {
      try { await api(`/sessions/${encodeURIComponent(finishedId)}/end`, { method: 'POST', body: '{}' }); }
      catch (_) {}
    }
    if (statePill) statePill.textContent = errorMessage ? 'Error' : 'Ended';
    if (errorMessage) {
      setStatus(errorMessage, 'error');
    } else {
      setStatus('Call ended. Your transcript is saved in Recordings & Transcripts.');
    }
  }

  startButton.addEventListener('click', async () => {
    if (!localBrainReady) {
      setStatus('Configure your AI Brain provider in AI Brain settings before starting.', 'error');
      return;
    }
    if (!$('#voiceTranscriptConsent')?.checked) {
      setStatus('Confirm transcript consent before starting the call.', 'error');
      return;
    }
    startButton.disabled = true;
    setCallInputsDisabled(true);
    setStatus('Connecting real-time Live Voice stream…', 'working');

    try {
      if (!playCtx) playCtx = createPlaybackContext(AudioContextClass);
      if (playCtx.state === 'suspended') playCtx.resume().catch(() => {});
    } catch (_) {}

    let micOk = false;
    let micErr = '';
    if (canRecord) {
      try {
        micOk = await startMicStream();
      } catch (err) {
        micErr = formatMicError(err);
        setStatus(micErr, 'error');
      }
    } else {
      micErr = 'Microphone capture requires HTTPS in Chrome, Edge, or Safari — text input still works.';
      setStatus(micErr, 'error');
    }

    try {
      const data = await api('/sessions', {
        method: 'POST',
        body: JSON.stringify({
          customer_name: $('#voiceCustomerName').value,
          customer_phone: $('#voiceCustomerPhone').value,
          customer_email: $('#voiceCustomerEmail').value,
          consent_to_recording: true,
          direction: dirSelect()?.value || 'INBOUND',
          language: langSelect()?.value || 'en-US',
        }),
      });
      const newCallId = data.call_id;
      controller.startCall(newCallId, { micReady: micOk, micError: micErr });
      const dirLabel = data.direction === 'OUTBOUND' ? 'Outbound Live Call' : 'Inbound Live Call';
      if ($('#voiceSessionTitle')) $('#voiceSessionTitle').textContent = `${dirLabel} · ${data.customer_name}`;
      startButton.textContent = 'Live call active';
      if (stopButton) stopButton.disabled = false;
      if (listenButton) {
        listenButton.disabled = !micOk;
        listenButton.textContent = 'Mute mic';
      }
      if (browserNote && !micOk) {
        browserNote.textContent = micErr;
      }

      const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${proto}//${location.host}/t/${encodeURIComponent(slug)}/api/voice-test/ws/${encodeURIComponent(newCallId)}`;

      const openWs = (attempt = 1) => {
        const attemptWs = new WebSocket(wsUrl);
        ws = attemptWs;
        attemptWs.binaryType = 'arraybuffer';
        let attemptReady = false;
        const connectTimer = setTimeout(() => {
          if (!attemptReady && ws === attemptWs && attemptWs.readyState !== WebSocket.CLOSED && attemptWs.readyState !== WebSocket.CLOSING) {
            controller.handleWsError('Voice connection timed out waiting for server ready.');
            try { attemptWs.close(); } catch (_) {}
          }
        }, 12000);

        attemptWs.onmessage = (event) => {
          if (ws !== attemptWs) return;
          if (typeof event.data !== 'string') {
            enqueuePcm24k(event.data);
            return;
          }
          let ev = {};
          try { ev = JSON.parse(event.data); } catch (_) { return; }
          if (ev.type === 'ready') {
            attemptReady = true;
            clearTimeout(connectTimer);
          }
          controller.handleWsEvent(ev);
        };

        attemptWs.onclose = () => {
          clearTimeout(connectTimer);
          if (ws !== attemptWs) return;
          const action = controller.handleWsClose(attempt, attemptReady);
          if (action === 'retry') {
            setTimeout(() => {
              if (controller.state.callId) openWs(attempt + 1);
            }, 800);
          }
        };

        attemptWs.onerror = () => {
          if (ws !== attemptWs) return;
          controller.handleWsError('WebSocket connection failed. Check HTTPS / network or Cloudflare tunnel.');
        };
      };
      openWs(1);
    } catch (error) {
      await cleanupCall(false, error.message || 'Unable to start live voice call.');
    }
  });

  listenButton.addEventListener('click', () => {
    controller.handleListenClick();
    if (browserNote && controller.state.micReady) {
      browserNote.textContent = controller.state.micMuted
        ? `Mic muted — click "${listenButton.textContent}" to resume.`
        : `Mic active (${captureMode}) — listening…`;
    }
  });

  textForm.addEventListener('submit', (event) => {
    event.preventDefault();
    const msg = textInput.value.trim();
    if (!msg || !ws || ws.readyState !== WebSocket.OPEN || !controller.state.callId) return;
    textInput.value = '';
    liveAiBubble = null;
    liveUserBubble = null;
    appendOrUpdateBubble('You', msg, true);
    liveUserBubble = null;
    controller.handleTextSubmit(msg);
  });

  stopButton.addEventListener('click', () => cleanupCall(true));
})(typeof globalThis !== 'undefined' ? globalThis : (typeof window !== 'undefined' ? window : this));
