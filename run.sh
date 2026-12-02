#!/usr/bin/env bash
set -e

echo "==================================================="
echo "    BookMyShow (BMS) Booking-Open Notifier"
echo "==================================================="

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# 1. Copy .env.example to .env if missing
if [ ! -f ".env" ]; then
    echo "[.env] Creating .env from .env.example..."
    cp .env.example .env
    echo "[.env] Created .env. Please configure SMTP_EMAIL and SMTP_APP_PASSWORD!"
fi

# 2. Check Python
PYTHON_BIN=""
if command -v python3 &>/dev/null; then
    PYTHON_BIN="python3"
elif command -v python &>/dev/null; then
    PYTHON_BIN="python"
else
    echo "[ERROR] Python 3.11+ is not found on PATH. Please install Python."
    exit 1
fi

# 3. Setup Virtual Environment
if [ ! -f "venv/bin/python" ]; then
    echo "[venv] Creating Python virtual environment in ./venv..."
    $PYTHON_BIN -m venv venv
fi

# 4. Install dependencies
echo "[deps] Checking and installing dependencies..."
./venv/bin/python -m pip install --upgrade pip --quiet
./venv/bin/python -m pip install -r requirements.txt --quiet

# 5. Playwright Chromium
echo "[playwright] Ensuring Chromium browser is installed..."
./venv/bin/playwright install chromium

# 6. Launch Application
echo ""
echo "==================================================="
echo "  Server starting at http://127.0.0.1:8000"
echo "  Open your browser and navigate to the link above."
echo "  Press CTRL+C in this terminal to stop the server."
echo "==================================================="
echo ""

exec ./venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level info
