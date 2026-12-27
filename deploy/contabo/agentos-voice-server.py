from __future__ import annotations

import logging
import re
import threading
from typing import Any

import numpy as np
from fastapi import FastAPI, Request, Response
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from piper import PiperVoice
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger("agentos.contabo_voice")

app = FastAPI(title="AgentOS Contabo Voice API")

stt_model = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=6)
kokoro = Kokoro(
    "/opt/agentos-voice/models/kokoro-v1.0.onnx",
    "/opt/agentos-voice/models/voices-v1.0.bin",
)
piper_ar = PiperVoice.load("/opt/agentos-voice/models/piper/ar_JO-kareem-medium.onnx")

_stt_lock = threading.Lock()
_tts_ar_lock = threading.Lock()
_tts_en_lock = threading.Lock()

_ENGLISH_STT_PROMPT = (
    "Dubai Marina, Downtown Dubai, Palm Jumeirah, JVC, Business Bay, "
    "AED, bedroom apartment, villa, viewing."
)
_MIN_STT_PCM_BYTES = 1600  # 50ms @ 16kHz signed PCM16 mono (32,000 bytes/sec)


class TtsReq(BaseModel):
    text: str
    language: str = "en-US"
    voice: str = "af_heart"


def _has_arabic_script(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text or ""))


def _has_speakable_chars(text: str) -> bool:
    return any(ch.isalnum() for ch in (text or ""))


def _resample_to_24k(samples: np.ndarray, src_rate: int) -> np.ndarray:
    if src_rate == 24000 or len(samples) == 0:
        return samples.astype(np.float32, copy=False)
    new_len = max(1, int(round(len(samples) * 24000.0 / float(src_rate))))
    x_old = np.linspace(0.0, 1.0, len(samples), endpoint=False)
    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
    return np.interp(x_new, x_old, samples).astype(np.float32)


def _transcribe_sync(pcm: np.ndarray, lang_code: str | None) -> tuple[str, str]:
    kwargs: dict[str, Any] = {
        "language": lang_code,
        "beam_size": 1,
        "vad_filter": False,
        "condition_on_previous_text": False,
    }
    if lang_code == "en":
        kwargs["initial_prompt"] = _ENGLISH_STT_PROMPT

    with _stt_lock:
        segments, info = stt_model.transcribe(pcm, **kwargs)
        text = " ".join(s.text.strip() for s in segments if s.text).strip()
        detected = getattr(info, "language", None) or lang_code or "en"
    return text, str(detected)


def _synthesize_ar_sync(clean: str) -> np.ndarray:
    with _tts_ar_lock:
        src_rate = int(getattr(piper_ar.config, "sample_rate", 22050))
        chunks: list[np.ndarray] = []
        try:
            for audio_chunk in piper_ar.synthesize(clean):
                arr = getattr(audio_chunk, "audio_float_array", None)
                if arr is None:
                    raw_bytes = getattr(audio_chunk, "audio_int16_bytes", b"")
                    if raw_bytes:
                        even_len = (len(raw_bytes) // 2) * 2
                        arr = np.frombuffer(raw_bytes[:even_len], dtype="<i2").astype(np.float32) / 32768.0
                    else:
                        continue
                chunks.append(np.asarray(arr, dtype=np.float32))
        except Exception as exc:
            logger.warning("piper_ar synthesis failed for %r: %s", clean[:60], exc)
            # Fallback: normalize Urdu/extended Arabic glyphs toward core Arabic/spaces if piper rejects a char
            fallback_map = str.maketrans({
                "پ": "ب",
                "چ": "ج",
                "گ": "ك",
                "ے": "ي",
                "ی": "ي",
                "ک": "ك",
                "ٹ": "ت",
                "ڈ": "د",
                "ڑ": "ر",
                "ں": "ن",
                "ہ": "ه",
                "ھ": "ه",
                "۔": ".",
            })
            normalized = clean.translate(fallback_map)
            chunks = []
            try:
                for audio_chunk in piper_ar.synthesize(normalized):
                    arr = getattr(audio_chunk, "audio_float_array", None)
                    if arr is None:
                        raw_bytes = getattr(audio_chunk, "audio_int16_bytes", b"")
                        if raw_bytes:
                            even_len = (len(raw_bytes) // 2) * 2
                            arr = np.frombuffer(raw_bytes[:even_len], dtype="<i2").astype(np.float32) / 32768.0
                        else:
                            continue
                    chunks.append(np.asarray(arr, dtype=np.float32))
            except Exception as fallback_exc:
                logger.warning("piper_ar fallback synthesis failed: %s", fallback_exc)
                return np.zeros(0, dtype=np.float32)

        samples = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
        return _resample_to_24k(samples, src_rate)


def _synthesize_en_sync(clean: str, voice: str) -> np.ndarray:
    with _tts_en_lock:
        try:
            samples, sr = kokoro.create(clean, voice=voice or "af_heart", speed=1.06, lang="en-us")
        except Exception as exc:
            logger.warning("kokoro synthesis failed for %r: %s", clean[:60], exc)
            return np.zeros(0, dtype=np.float32)
        arr = np.asarray(samples, dtype=np.float32)
        return _resample_to_24k(arr, int(sr))


@app.get("/voice-api/health")
def health():
    return {"ok": True, "stt": "faster-whisper-base", "tts": ["kokoro-82m", "piper-ar"]}


@app.post("/voice-api/stt")
async def stt(request: Request, language: str = ""):
    raw = await request.body()
    even_len = (len(raw) // 2) * 2
    raw = raw[:even_len]

    lang_code: str | None = None
    raw_lang = (language or "").strip()
    if raw_lang and raw_lang.lower() != "auto":
        lang_code = raw_lang.split("-")[0].lower() or None

    if not raw or len(raw) < _MIN_STT_PCM_BYTES:
        return {"text": "", "language": lang_code or "en"}

    pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    text, detected = await run_in_threadpool(_transcribe_sync, pcm, lang_code)
    return {"text": text, "language": detected}


@app.post("/voice-api/tts")
async def tts(req: TtsReq):
    clean = (req.text or "").strip()
    if not clean or not _has_speakable_chars(clean):
        return Response(content=b"", media_type="application/octet-stream")

    if _has_arabic_script(clean):
        samples = await run_in_threadpool(_synthesize_ar_sync, clean)
    else:
        samples = await run_in_threadpool(_synthesize_en_sync, clean, req.voice or "af_heart")

    if len(samples) == 0:
        return Response(content=b"", media_type="application/octet-stream")

    pcm16 = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    return Response(content=pcm16, media_type="application/octet-stream")
