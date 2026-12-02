import asyncio
import logging
import os
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from logging.handlers import RotatingFileHandler
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from app.config import settings
from app.db import init_db
from app.api import auth, catalog, notifications, sync, system
from app.engine.scheduler import scheduler
from app.bms.session import session_manager
from app.bms.client import bms_client

# Setup logging
LOGS_DIR = Path("logs")
LOGS_DIR.mkdir(parents=True, exist_ok=True)
log_file = LOGS_DIR / "app.log"

file_handler = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

stream_handler = logging.StreamHandler(sys.stdout)
stream_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    handlers=[file_handler, stream_handler]
)
logger = logging.getLogger("bms_app")

# Single instance lock using a dedicated local socket
_lock_socket = None


def acquire_instance_lock():
    global _lock_socket
    if "pytest" in sys.modules or os.environ.get("TESTING") == "1":
        return
    LOCK_PORT = 29871
    try:
        _lock_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        _lock_socket.bind(("127.0.0.1", LOCK_PORT))
        _lock_socket.listen(1)
        logger.info(f"Single instance lock acquired on port {LOCK_PORT}")
    except socket.error:
        logger.error(f"Another instance of BMS Notifier is already running (port {LOCK_PORT} busy). Exiting.")
        sys.exit(1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Acquire single-instance lock
    acquire_instance_lock()

    logger.info("Initializing database...")
    init_db()

    # Pre-initialize browser session if not mock mode
    if not settings.MOCK_BMS:
        logger.info("Initializing BMS session in background...")
        asyncio.create_task(session_manager.initialize())

    # Start notification scheduler
    logger.info("Starting notification scheduler supervisor...")
    await scheduler.start()

    # Startup self-check
    async def perform_startup_check():
        if settings.MOCK_BMS:
            logger.warning("==================================================================")
            logger.warning("⚠️  WARNING: MOCK_BMS IS ON - SERVING MOCK DATA, NOT REAL BMS DATA")
            logger.warning("==================================================================")
            return

        await asyncio.sleep(2)
        logger.info(f"Performing live startup self-check against BookMyShow for city '{settings.DEFAULT_CITY}'...")
        try:
            theatres_res = await bms_client.get_theatres(city=settings.DEFAULT_CITY)
            t_count = len(theatres_res.get("data", []))
            logger.info(f"LIVE OK: {t_count} theatres in {settings.DEFAULT_CITY}")
        except Exception as e:
            logger.error(f"LIVE FAILED: {e}")

    asyncio.create_task(perform_startup_check())

    yield

    # Graceful shutdown
    logger.info("Shutting down BMS Notifier...")
    await scheduler.stop()
    await bms_client.close()
    await session_manager.close()

    global _lock_socket
    if _lock_socket:
        _lock_socket.close()
        _lock_socket = None
    logger.info("Shutdown complete.")


app = FastAPI(
    title="BookMyShow Booking-Open Notifier",
    description="Watches BookMyShow and emails immediately when tickets open",
    version="1.0.0",
    lifespan=lifespan
)

@app.middleware("http")
async def add_no_cache_headers(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

# Include API Routers
app.include_router(auth.router)
app.include_router(catalog.router)
app.include_router(notifications.router)
app.include_router(sync.router)
app.include_router(system.router)

# Mount static files
static_dir = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/")
def serve_index():
    return FileResponse(
        static_dir / "index.html",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )
