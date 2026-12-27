# Local Voice Test setup

The Voice Test can use local speech models instead of paid audio APIs:

1. Start the AgentOS machine with an internet connection and run `setup_voice.cmd` once. It installs Faster-Whisper and Piper and downloads the configured model files into `storage/voice_models/`.
2. Restart AgentOS with `run.cmd`.
3. Open **Communication → Voice Test** in a browser with microphone access. The browser must use HTTPS or localhost.
4. Start a session, record a message, then select **Stop & send voice**. Whisper transcribes it on the AgentOS machine, the configured AgentOS Brain processes the text, and Piper creates a WAV reply locally. Select **Play agent voice** if the browser blocks automatic playback.

The defaults are Faster-Whisper `base` with CPU `int8`, and Piper `en_US-lessac-medium`. Change `AGENTOS_WHISPER_MODEL` or `AGENTOS_PIPER_VOICE` in `.env` before running setup to use different models. Setup requires internet access to install packages and download models; after that, the speech pipeline can run offline. Ollama must also be running with the configured Qwen model available for a fully local Brain response.

For a browser Voice Test, AgentOS saves a playable WAV conversation containing the customer recording and local Piper reply, along with the recognized transcript, only after the user consents. The recording is stored under `storage/voice_recordings/` and can be played from Communication → Recordings & Transcripts by users with recording access. Redacting the call record removes its local audio file and transcript.
