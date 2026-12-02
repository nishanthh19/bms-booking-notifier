@echo off
setlocal enabledelayedexpansion

echo ===================================================
echo     BookMyShow (BMS) Booking-Open Notifier
echo ===================================================

cd /d "%~dp0"

:: 1. Copy .env.example to .env if not exists
if not exist ".env" (
    echo [.env] Creating .env from .env.example...
    copy .env.example .env >nul
    echo [.env] Created .env. Please configure your SMTP_EMAIL and SMTP_APP_PASSWORD!
)

:: 2. Check Python
where python >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python 3.11+ is not found on PATH. Please install Python.
    pause
    exit /b 1
)

:: 3. Setup Virtual Environment
if not exist "venv\Scripts\python.exe" (
    echo [venv] Creating Python virtual environment in .\venv...
    python -m venv venv
    if %ERRORLEVEL% neq 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

:: 4. Upgrade pip and install dependencies
echo [deps] Checking and installing dependencies...
call .\venv\Scripts\python.exe -m pip install --upgrade pip --quiet
call .\venv\Scripts\python.exe -m pip install -r requirements.txt --quiet

:: 5. Install Playwright Chromium
echo [playwright] Ensuring Chromium browser is installed...
call .\venv\Scripts\playwright.exe install chromium

:: 6. Launch Application
echo.
echo ===================================================
echo   Server starting at http://127.0.0.1:8000
echo   Open your browser and navigate to the link above.
echo   Press CTRL+C in this terminal to stop the server.
echo ===================================================
echo.

call .\venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --log-level info

pause
