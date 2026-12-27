@echo off
setlocal
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
  echo AgentOS virtual environment not found. Run setup.cmd first.
  exit /b 1
)
.venv\Scripts\python.exe -m pip install "faster-whisper>=1.1,<2" "piper-tts>=1.3,<2"
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe scripts\setup_local_voice.py
if errorlevel 1 exit /b 1
echo.
echo Local AgentOS voice setup completed.
echo Restart AgentOS with run.cmd, then open Communication - Voice Test.
