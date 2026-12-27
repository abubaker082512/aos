@echo off
setlocal
cd /d %~dp0
if not exist .venv (
  py -m venv .venv 2>nul || python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
python scripts\setup.py
if errorlevel 1 exit /b 1
echo.
echo AgentOS Phase 1 setup completed successfully.
pause
