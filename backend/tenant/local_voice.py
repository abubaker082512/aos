from __future__ import annotations

import io
import json
import logging
import threading
import uuid
from pathlib import Path
from typing import Any
import wave

from backend.core.config import ROOT, settings


VOICE_ROOT = ROOT / "storage" / "voice_models"
VOICE_RECORDING_ROOT = ROOT / "storage" / "voice_recordings"
WHISPER_CACHE = VOICE_ROOT / "whisper"
PIPER_DIR = VOICE_ROOT / "piper"
SETUP_MARKER = VOICE_ROOT / "setup.json"
_whisper_model = None
_piper_voice = None
_model_lock = threading.Lock()
_whisper_lock = threading.Lock()
_piper_lock = threading.Lock()
logger = logging.getLogger(__name__)


class LocalVoiceError(ValueError):
    pass


def piper_model_path() -> Path:
    return PIPER_DIR / f"{settings.voice_piper_model}.onnx"


def _setup_matches() -> bool:
    try:
        marker = json.loads(SETUP_MARKER.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False
    return (
        marker.get("whisper_model") == settings.voice_whisper_model
        and marker.get("piper_model") == settings.voice_piper_model
        and any(WHISPER_CACHE.rglob("model.bin"))
        and piper_model_path().is_file()
        and piper_model_path().with_suffix(".onnx.json").is_file()
    )


def status() -> dict[str, Any]:
    try:
        import importlib.util
        dependencies_ready = bool(
            importlib.util.find_spec("faster_whisper")
            and importlib.util.find_spec("piper")
        )
    except (ImportError, ValueError):
        dependencies_ready = False
    assets_ready = _setup_matches()
    return {
        "ready": dependencies_ready and assets_ready,
        "whisper_model": settings.voice_whisper_model,
        "piper_voice": settings.voice_piper_model,
        "message": (
            "Local Whisper and Piper are ready. Voice is processed on this AgentOS computer."
            if dependencies_ready and assets_ready
            else "Run setup_voice.cmd once while online to install and download the local speech models."
        ),
    }


def _load_whisper():
    global _whisper_model
    if _whisper_model is None:
        if not status()["ready"]:
            raise LocalVoiceError(
                "Local speech models are not set up. Run setup_voice.cmd once while online, then restart AgentOS."
            )
        with _model_lock:
            if _whisper_model is None:
                try:
                    from faster_whisper import WhisperModel
                    _whisper_model = WhisperModel(
                        settings.voice_whisper_model,
                        device="cpu",
                        compute_type="int8",
                        download_root=str(WHISPER_CACHE),
                        local_files_only=True,
                    )
                except Exception as exc:
                    raise LocalVoiceError(
                        "The local Whisper model could not load. Run setup_voice.cmd again."
                    ) from exc
    return _whisper_model


def _load_piper():
    global _piper_voice
    if _piper_voice is None:
        if not status()["ready"]:
            raise LocalVoiceError(
                "Local speech models are not set up. Run setup_voice.cmd once while online, then restart AgentOS."
            )
        with _model_lock:
            if _piper_voice is None:
                try:
                    from piper import PiperVoice
                    _piper_voice = PiperVoice.load(str(piper_model_path()))
                except Exception as exc:
                    raise LocalVoiceError(
                        "The local Piper voice could not load. Run setup_voice.cmd again."
                    ) from exc
    return _piper_voice


def _decode_mono_16khz(audio: bytes):
    import av
    import numpy as np

    chunks = []
    with av.open(io.BytesIO(audio), mode="r") as container:
        if not container.streams.audio:
            raise ValueError("The recording has no audio stream.")
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
        for frame in container.decode(stream):
            chunks.extend(
                converted.to_ndarray().reshape(-1)
                for converted in resampler.resample(frame)
            )
        chunks.extend(
            converted.to_ndarray().reshape(-1)
            for converted in resampler.resample(None)
        )
    if not chunks:
        raise ValueError("The recording contains no decodable audio.")
    return np.concatenate(chunks).astype(np.float32, copy=False)


def _voice_recording_path(tenant_id: str, call_id: str) -> Path:
    tenant_key = str(uuid.UUID(str(tenant_id)))
    call_key = str(uuid.UUID(str(call_id)))
    return VOICE_RECORDING_ROOT / tenant_key / call_key / "conversation.wav"


def transcribe(audio: bytes) -> str:
    if not audio or len(audio) > 20 * 1024 * 1024:
        raise LocalVoiceError("Record a short voice message (maximum 20 MB).")
    model = _load_whisper()
    try:
        with _whisper_lock:
            samples = _decode_mono_16khz(audio)
            segments, _info = model.transcribe(
                samples, beam_size=3, vad_filter=True,
            )
            text = " ".join(segment.text.strip() for segment in segments).strip()
    except Exception as exc:
        logger.exception("Local Whisper could not decode a browser voice-test recording")
        raise LocalVoiceError(
            "Whisper could not decode this browser recording. Try recording again or use text entry."
        ) from exc
    if not text:
        raise LocalVoiceError("I couldn’t hear any words. Please record again.")
    return text[:5000]


def synthesize(text: str) -> bytes:
    clean = str(text or "").strip()[:2500]
    if not clean:
        raise LocalVoiceError("There is no reply text to speak.")
    voice = _load_piper()
    output = io.BytesIO()
    try:
        with _piper_lock:
            with wave.open(output, "wb") as wav_file:
                voice.synthesize_wav(clean, wav_file)
    except Exception as exc:
        raise LocalVoiceError("Piper could not generate the local voice reply.") from exc
    return output.getvalue()


def save_voice_test_recording(
    tenant: dict[str, Any], user: dict[str, Any], *, call_id: str,
    customer_audio: bytes, agent_audio: bytes | None,
) -> int:
    """Append both sides of a consented browser voice test to a local WAV."""
    import numpy as np

    if not customer_audio or len(customer_audio) > 20 * 1024 * 1024:
        raise LocalVoiceError("The customer recording is empty or too large to save.")
    if not agent_audio:
        raise LocalVoiceError("AgentOS did not produce local reply audio, so this full conversation was not saved.")
    customer_samples = _decode_mono_16khz(customer_audio)
    agent_samples = _decode_mono_16khz(agent_audio)
    path = _voice_recording_path(str(tenant["id"]), call_id)
    recording_uri = f"agentos-local://voice-test/{uuid.UUID(str(call_id))}"

    from backend.tenant.service import tenant_conn
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """SELECT created_by,campaign_name,consent_notice_given,
                      recording_consent_obtained,voice_state_json
               FROM calls WHERE id=%s FOR UPDATE""",
            (call_id,),
        ).fetchone()
        if (not row or str(row.get("created_by")) != str(user["id"])
                or row.get("campaign_name") != "AGENTOS_BROWSER_VOICE_TEST"
                or not row.get("consent_notice_given")
                or not row.get("recording_consent_obtained")):
            raise LocalVoiceError("The recording was not saved because recording consent could not be confirmed.")

        previous = _decode_mono_16khz(path.read_bytes()) if path.is_file() else np.zeros(0, dtype=np.float32)
        pause = np.zeros(6400, dtype=np.float32)
        parts = []
        if previous.size:
            parts.extend((previous, pause))
        parts.append(customer_samples)
        parts.extend((pause, agent_samples))
        combined = np.concatenate(parts)
        pcm = (np.clip(combined, -1.0, 1.0) * 32767).astype("<i2", copy=False)

        output = io.BytesIO()
        with wave.open(output, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(16000)
            wav_file.writeframes(pcm.tobytes())
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".wav.tmp")
        temporary.write_bytes(output.getvalue())
        temporary.replace(path)

        state = dict(row.get("voice_state_json") or {})
        turn_count = int(state.get("recording_turn_count") or 0) + 1
        state["recording_turn_count"] = turn_count
        conn.execute(
            """UPDATE calls SET recording_uri=%s,voice_state_json=%s::jsonb,
                      updated_at=NOW() WHERE id=%s""",
            (recording_uri, json.dumps(state, default=str), call_id),
        )
    return turn_count


def get_voice_test_recording(
    tenant: dict[str, Any], call_id: str, recording_uri: str,
) -> bytes | None:
    expected = f"agentos-local://voice-test/{uuid.UUID(str(call_id))}"
    if recording_uri != expected:
        return None
    path = _voice_recording_path(str(tenant["id"]), call_id)
    try:
        return path.read_bytes()
    except OSError:
        return None


def delete_voice_test_recording(tenant: dict[str, Any], call_id: str) -> None:
    path = _voice_recording_path(str(tenant["id"]), call_id)
    try:
        path.unlink(missing_ok=True)
        path.parent.rmdir()
    except OSError:
        logger.exception("Could not remove a redacted local voice-test recording")
