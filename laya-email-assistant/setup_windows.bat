@echo off
setlocal
where py >nul 2>nul
if errorlevel 1 (
  echo Python launcher not found. Install Python 3.11 or 3.12 and enable Add Python to PATH.
  pause
  exit /b 1
)
py -3.11 -m venv .venv
if errorlevel 1 py -3 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env copy .env.example .env
if not exist secrets mkdir secrets
if not exist data mkdir data
echo.
echo Setup complete. Add your Google OAuth Desktop client JSON to secrets\client_secret.json.
echo Then run authorize_windows.bat.
pause
