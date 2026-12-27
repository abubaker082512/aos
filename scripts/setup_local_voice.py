from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.core.config import settings
from backend.tenant.local_voice import PIPER_DIR, SETUP_MARKER, WHISPER_CACHE, piper_model_path


def main() -> int:
    WHISPER_CACHE.mkdir(parents=True, exist_ok=True)
    PIPER_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Preparing Faster-Whisper model: {settings.voice_whisper_model}")
    try:
        from faster_whisper import WhisperModel
        WhisperModel(
            settings.voice_whisper_model,
            device="cpu",
            compute_type="int8",
            download_root=str(WHISPER_CACHE),
        )
    except Exception as exc:
        print(f"Could not prepare the Whisper model: {exc}")
        return 1

    model_path = piper_model_path()
    config_path = model_path.with_suffix(".onnx.json")
    if not model_path.is_file() or not config_path.is_file():
        print(f"Downloading Piper voice: {settings.voice_piper_model}")
        result = subprocess.run(
            [sys.executable, "-m", "piper.download_voices",
             "--download-dir", str(PIPER_DIR), settings.voice_piper_model],
            cwd=ROOT,
            check=False,
        )
        if result.returncode:
            print("Could not download the Piper voice. Check your internet connection and retry.")
            return result.returncode

    try:
        from piper import PiperVoice
        PiperVoice.load(str(model_path))
    except Exception as exc:
        print(f"Could not load the Piper voice: {exc}")
        return 1

    SETUP_MARKER.write_text(json.dumps({
        "whisper_model": settings.voice_whisper_model,
        "piper_model": settings.voice_piper_model,
    }, indent=2), encoding="utf-8")
    print("Local voice setup complete. Whisper and Piper are ready for offline use.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
