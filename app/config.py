import hashlib
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load .env file
load_dotenv(BASE_DIR / ".env")


def _normalize_db_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


class Settings:
    SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_EMAIL: str = os.getenv("SMTP_EMAIL", "")
    SMTP_APP_PASSWORD: str = os.getenv("SMTP_APP_PASSWORD", "")
    MAIL_FROM_NAME: str = os.getenv("MAIL_FROM_NAME", "BMS Notifier")

    DEFAULT_INTERVAL_SECONDS: int = int(os.getenv("DEFAULT_INTERVAL_SECONDS", "15"))
    MIN_INTERVAL_SECONDS: int = int(os.getenv("MIN_INTERVAL_SECONDS", "5"))
    MAX_INTERVAL_SECONDS: int = int(os.getenv("MAX_INTERVAL_SECONDS", "3600"))

    DEFAULT_CITY: str = os.getenv("DEFAULT_CITY", "bengaluru")

    HOST: str = os.getenv("HOST", "127.0.0.1")
    PORT: int = int(os.getenv("PORT", "8000"))
    HEADLESS: bool = os.getenv("HEADLESS", "true").lower() in ("true", "1", "yes")
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    SESSION_REFRESH_MINUTES: int = int(os.getenv("SESSION_REFRESH_MINUTES", "20"))

    MOCK_BMS: bool = os.getenv("MOCK_BMS", "false").lower() in ("true", "1", "yes")
    DATABASE_URL: str = _normalize_db_url(
        os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR}/bms_notifier.db")
    )

    # Single-account authentication (shared across local & cloud)
    AUTH_USERNAME: str = os.getenv("AUTH_USERNAME", "nishanthh19")
    AUTH_PASSWORD: str = os.getenv("AUTH_PASSWORD", "12345678")
    AUTH_SECRET: str = os.getenv("AUTH_SECRET", "")

    # Optional peer instance URL for offline <-> online auto-sync
    SYNC_REMOTE_URL: str = os.getenv("SYNC_REMOTE_URL", "").strip().rstrip("/")

    @property
    def effective_auth_secret(self) -> str:
        if self.AUTH_SECRET:
            return self.AUTH_SECRET
        seed = f"{self.AUTH_USERNAME}:{self.AUTH_PASSWORD}:bms-radar-signing-key"
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()

    @property
    def is_smtp_configured(self) -> bool:
        return bool(self.SMTP_EMAIL and self.SMTP_APP_PASSWORD)


settings = Settings()
