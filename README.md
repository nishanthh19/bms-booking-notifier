# 🎟️ BookMyShow (BMS) Booking-Open Notifier

A self-hosted, real-time BookMyShow ticket monitor that watches for showtimes at your selected theatre and sends an **instant email alert** the moment bookings open for your chosen movie, language, format, and date.

Runs 100% free — either locally on your PC or deployed to any Docker-compatible cloud platform.

> [!NOTE]
> **Terms & Usage Notice**: This tool is intended strictly for personal, low-volume monitoring of movie releases. The scheduler groups identical `(city, movie_id, date)` checks and adds randomized polling jitter (default 15s interval) to keep request rates minimal.

---

## ✨ Key Features

- **100% Live BookMyShow Data**: Uses a hybrid Playwright + HTTP/2 scraping engine with zero mocked/hardcoded fallback data in production mode.
- **Dependent Selection Flow**:
  1. **City** → dynamically resolves live BMS region codes.
  2. **Theatre** → fetches live cinemas operating in the selected city.
  3. **Movie** → deduplicated into two clear groups:
     - **🎬 Now showing at this theatre**
     - **⏳ Upcoming in this city** *(includes city advance-release titles not yet open at the chosen theatre and coming-soon movies)*
  4. **Language** & **Format** → mapped to each movie's actual formats (plus wildcard **`Any Language`** / **`Any Format`** support).
  5. **Date** → checks today through the next 14 days, accurately detecting BMS date-redirect fallback so future dates never trigger false positives.
- **Real-Time Notification Manager**:
  - Live **Asia/Kolkata (IST)** `HH:mm:ss` timestamps and active polling spinner.
  - Pause, resume, edit interval/email, view event history, or delete watchers.
  - Persistent SQLite storage (`bms_notifier.db`) survives restarts.
- **Instant Gmail Alerts**: Sends HTML + plain-text emails via SMTP (`aiosmtplib`) with showtimes and booking details, then automatically marks the watcher as `triggered`.

---

## ⚡ Quick Start (Local PC)

### Windows
Double-click `run.bat` or run in PowerShell / Command Prompt:
```bat
run.bat
```

### macOS / Linux
```bash
chmod +x run.sh
./run.sh
```

Both scripts automatically create `.env` from `.env.example`, set up a Python virtual environment (`venv/`), install packages from `requirements.txt`, install Playwright Chromium, and start Uvicorn on **`http://127.0.0.1:8000`**.

---

## ☁️ Cloud Deployment (Docker / Render / Railway / Fly.io / VPS)

A production `Dockerfile` and `.dockerignore` are included so you can deploy directly from GitHub to any container host.

### 1. Deploy with Docker
```bash
docker build -t bms-notifier .
docker run -d \
  --name bms-notifier \
  -p 8000:8000 \
  -e HEADLESS=true \
  -e HOST=0.0.0.0 \
  -e PORT=8000 \
  -e DEFAULT_CITY=coimbatore \
  -e SMTP_HOST=smtp.gmail.com \
  -e SMTP_PORT=587 \
  -e SMTP_EMAIL=your-email@gmail.com \
  -e SMTP_APP_PASSWORD="xxxx xxxx xxxx xxxx" \
  -v bms_data:/app \
  bms-notifier
```

### 2. Deploy on PaaS (Render, Railway, Fly.io, DigitalOcean App Platform)
1. Connect this GitHub repository as a **Docker** web service.
2. Set the **Environment Variables** in your cloud dashboard:
   - `HEADLESS=true` *(required on headless cloud servers)*
   - `HOST=0.0.0.0`
   - `PORT=8000` *(most PaaS providers inject `PORT` automatically; the container respects `$PORT`)*
   - `DEFAULT_CITY=coimbatore` *(or your preferred BMS city slug)*
   - `SMTP_HOST=smtp.gmail.com`
   - `SMTP_PORT=587`
   - `SMTP_EMAIL=your-email@gmail.com`
   - `SMTP_APP_PASSWORD=xxxx xxxx xxxx xxxx`
   - `MOCK_BMS=false`
3. *(Optional)* Attach a persistent disk/volume if you want `bms_notifier.db` to persist across container redeploys, or point `DATABASE_URL` to an external PostgreSQL/SQLite path.

> [!TIP]
> BookMyShow relies on Cloudflare protection, which can sometimes challenge datacenter IP ranges more strictly than residential IPs. If deployed to a cloud provider, Playwright automatically handles browser-based session bootstrapping in headless mode (`HEADLESS=true`).

---

## ⚙️ Environment Variables

Copy `.env.example` to `.env` for local runs, or configure them in your cloud provider's environment settings:

| Variable | Default | Description |
|---|---|---|
| `SMTP_HOST` | `smtp.gmail.com` | SMTP server hostname |
| `SMTP_PORT` | `587` | SMTP server port (STARTTLS) |
| `SMTP_EMAIL` | *(empty)* | Sender Gmail address |
| `SMTP_APP_PASSWORD` | *(empty)* | 16-character Gmail App Password |
| `MAIL_FROM_NAME` | `BMS Notifier` | Display name in alert emails |
| `DEFAULT_CITY` | `bengaluru` | Default city slug loaded on startup |
| `DEFAULT_INTERVAL_SECONDS` | `15` | Default polling interval (seconds) |
| `MIN_INTERVAL_SECONDS` | `5` | Minimum allowed polling interval |
| `MAX_INTERVAL_SECONDS` | `3600` | Maximum allowed polling interval |
| `HOST` | `127.0.0.1` | Bind host (`0.0.0.0` in cloud/Docker) |
| `PORT` | `8000` | HTTP server port |
| `HEADLESS` | `true` | Run Playwright Chromium headlessly (`true` for cloud) |
| `LOG_LEVEL` | `INFO` | Application logging level |
| `SESSION_REFRESH_MINUTES` | `20` | Interval to refresh Playwright session cookies |
| `DATABASE_URL` | `sqlite:///.../bms_notifier.db` | SQLAlchemy database connection URL |
| `MOCK_BMS` | `false` | Set `true` only for offline end-to-end testing |

---

## 📧 Email Configuration (Gmail App Password)

To receive real-time email alerts, configure Gmail with an **App Password**:

1. Go to your [Google Account Security](https://myaccount.google.com/security).
2. Ensure **2-Step Verification** is enabled.
3. Open **App passwords** (`https://myaccount.google.com/apppasswords`).
4. Enter an app name like `BMS Notifier` and click **Create**.
5. Copy the 16-character generated password into `SMTP_APP_PASSWORD`.
6. Use the **⚙️ Settings → Send Test Email** button in the UI to confirm delivery.

---

## 🏗️ Project Structure

```text
├── app/
│   ├── main.py              # FastAPI app, startup self-check, no-cache middleware, static UI
│   ├── config.py            # Environment configuration
│   ├── db.py                # SQLAlchemy setup & migrations
│   ├── models.py            # Notification & NotificationEvent ORM models
│   ├── schemas.py           # Pydantic request/response schemas
│   ├── api/
│   │   ├── catalog.py       # /api/catalog/* endpoints (cities, theatres, movies, options, dates)
│   │   ├── notifications.py # CRUD + pause/resume/events endpoints
│   │   └── system.py        # /api/health, /api/settings, /api/system/test-email
│   ├── bms/
│   │   ├── session.py       # Playwright browser context & cookie/header bootstrap
│   │   ├── client.py        # Live BookMyShow catalog & showtimes scraper
│   │   ├── parsers.py       # BMS JSON/DOM payload parsers
│   │   └── discovery.py     # Discovery helper for inspecting BMS endpoints
│   ├── engine/
│   │   ├── matcher.py       # Theatre, language, format (incl. Any Language/Format) matcher
│   │   └── scheduler.py     # Async grouped polling engine with jitter
│   ├── mailer/
│   │   └── mailer.py        # Async SMTP email sender
│   └── static/              # Vanilla HTML/CSS/JS single-page UI
├── scripts/
│   └── verify_live.py       # Live parity check against BookMyShow
├── tests/                   # Unit & integration tests + fixtures
├── Dockerfile               # Cloud-ready container image with Playwright Chromium
├── .dockerignore
├── .env.example
├── requirements.txt
├── run.bat                  # One-command Windows launcher
└── run.sh                   # One-command macOS/Linux launcher
```

---

## 🧪 Testing & Verification

### Unit & Integration Tests
```bash
pytest -v
```
Tests cover:
- **Matcher**: Open shows, not-open states, format/language matching (including wildcard `Any Format` / `Any Language`), wrong theatre, and sold-out handling.
- **Parsers**: Theatre and showtime parsing with saved fixtures under `tests/fixtures/`.
- **Scheduler**: Grouped `(city, movie_id, date)` polling cycles, live interval updates, and past-date expiration.
- **Mailer & E2E API**: Email rendering/delivery and full REST lifecycle in mock mode.

### Live BookMyShow Parity Check
With the server running:
```bash
python scripts/verify_live.py coimbatore
```
Also inspect `GET /api/debug/source` (or click **🔍 Live Source / Debug** in the UI) to verify live upstream BMS URLs and parse counts.

---

## 🚀 Running on Boot (Optional)

### Windows (Startup Folder or Task Scheduler)
1. Press `Win + R`, run `shell:startup`, and create a shortcut to `run.bat` (or schedule a task in **Task Scheduler** starting in your project directory).

### Linux (`systemd`)
Create `/etc/systemd/system/bms-notifier.service`:
```ini
[Unit]
Description=BookMyShow Notifier
After=network.target

[Service]
Type=simple
User=your_user
WorkingDirectory=/path/to/bms-booking-notifier
ExecStart=/path/to/bms-booking-notifier/run.sh
Restart=on-failure

[Install]
WantedBy=multi-user.target
```
Then run:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bms-notifier
```

---

## 🛠️ Troubleshooting

| Issue | Cause & Solution |
|---|---|
| **"Email not configured" banner** | Set `SMTP_EMAIL` and `SMTP_APP_PASSWORD` in `.env` or cloud environment variables, then test via **⚙️ Settings**. |
| **"Another instance of BMS Notifier is already running"** | Single-instance lock on port `29871` detected an existing process. Stop the previous instance before starting a new one. |
| **Cloudflare block (403)** | BMS WAF blocked direct `httpx` requests. The hybrid engine automatically falls back to Playwright Chromium to refresh cookies. |
| **"Interval must be between 5s and 3600s"** | Polling intervals are clamped between 5 seconds and 1 hour to avoid rate-limiting. |
