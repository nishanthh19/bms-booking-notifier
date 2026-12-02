from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.auth import require_auth
from app.db import get_db
from app.schemas import SettingResponse, SettingUpdate, TestEmailRequest, ScraperStatusResponse
from app.config import settings
from app.engine.scheduler import scheduler
from app.bms.client import bms_client
from app.mailer.mailer import mailer

router = APIRouter(prefix="", tags=["system"])


@router.get("/api/health")
def health_check():
    return {
        "status": "healthy",
        "mock_bms": settings.MOCK_BMS,
        "smtp_configured": settings.is_smtp_configured
    }


@router.get("/api/settings", response_model=SettingResponse, dependencies=[Depends(require_auth)])
def get_settings(db: Session = Depends(get_db)):
    default_interval = scheduler.get_global_default_interval(db)
    return {
        "default_interval_seconds": default_interval,
        "min_interval_seconds": settings.MIN_INTERVAL_SECONDS,
        "max_interval_seconds": settings.MAX_INTERVAL_SECONDS,
        "default_city": settings.DEFAULT_CITY,
        "is_smtp_configured": settings.is_smtp_configured,
        "mock_bms": settings.MOCK_BMS
    }


@router.post("/api/settings", response_model=SettingResponse, dependencies=[Depends(require_auth)])
def update_settings(payload: SettingUpdate, db: Session = Depends(get_db)):
    scheduler.set_global_default_interval(db, payload.default_interval_seconds)
    return get_settings(db)


@router.post("/api/system/test-email", dependencies=[Depends(require_auth)])
async def send_test_email(payload: TestEmailRequest):
    if not settings.is_smtp_configured:
        raise HTTPException(
            status_code=400,
            detail="SMTP is not configured. Please add SMTP_EMAIL and SMTP_APP_PASSWORD to .env file."
        )

    success = await mailer.send_test_email(str(payload.to))
    if not success:
        raise HTTPException(
            status_code=500,
            detail="Failed to send test email. Check your SMTP credentials and Gmail App Password."
        )

    return {"message": f"Test email sent successfully to {payload.to}"}


@router.get("/api/system/scraper-status", response_model=ScraperStatusResponse, dependencies=[Depends(require_auth)])
def get_scraper_status():
    return bms_client.status
