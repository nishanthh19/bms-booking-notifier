from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.db import get_db
from app.models import Notification, EventLog, utc_now
from app.schemas import (
    NotificationCreate,
    NotificationUpdate,
    NotificationResponse,
    EventLogResponse
)
from app.auth import require_auth
from app.api.sync import record_tombstone, trigger_background_sync_safe
from app.engine.scheduler import scheduler
from app.config import settings

router = APIRouter(prefix="/api/notifications", tags=["notifications"], dependencies=[Depends(require_auth)])


@router.get("", response_model=List[NotificationResponse])
def list_notifications(
    status: Optional[str] = Query(default=None),
    db: Session = Depends(get_db)
):
    query = db.query(Notification).order_by(Notification.created_at.desc())
    if status:
        query = query.filter(Notification.status == status)
    return query.all()


@router.post("", response_model=NotificationResponse)
def create_notification(
    payload: NotificationCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    interval = payload.interval_seconds
    if not interval:
        interval = scheduler.get_global_default_interval(db)

    # Validate interval limits
    if interval < settings.MIN_INTERVAL_SECONDS or interval > settings.MAX_INTERVAL_SECONDS:
        raise HTTPException(
            status_code=400,
            detail=f"Interval must be between {settings.MIN_INTERVAL_SECONDS}s and {settings.MAX_INTERVAL_SECONDS}s"
        )

    notif = Notification(
        movie_id=payload.movie_id,
        movie_name=payload.movie_name,
        language=payload.language,
        format=payload.format,
        theatre_id=payload.theatre_id,
        theatre_name=payload.theatre_name,
        city=payload.city.lower().strip(),
        date=payload.date,
        email=str(payload.email),
        interval_seconds=interval,
        status="active",
        last_result_text="Pending first check..."
    )
    db.add(notif)
    db.commit()
    db.refresh(notif)

    db.add(EventLog(
        notification_id=notif.id,
        event_type="created",
        message=f"Watching for {notif.movie_name} ({notif.language}, {notif.format}) at {notif.theatre_name} every {notif.interval_seconds}s"
    ))
    db.commit()
    background_tasks.add_task(trigger_background_sync_safe)

    return notif


@router.get("/{notif_id}", response_model=NotificationResponse)
def get_notification(notif_id: str, db: Session = Depends(get_db)):
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")
    return notif


@router.put("/{notif_id}", response_model=NotificationResponse)
def update_notification(
    notif_id: str,
    payload: NotificationUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")

    if payload.movie_id is not None:
        notif.movie_id = payload.movie_id
    if payload.movie_name is not None:
        notif.movie_name = payload.movie_name
    if payload.language is not None:
        notif.language = payload.language
    if payload.format is not None:
        notif.format = payload.format
    if payload.theatre_id is not None:
        notif.theatre_id = payload.theatre_id
    if payload.theatre_name is not None:
        notif.theatre_name = payload.theatre_name
    if payload.city is not None:
        notif.city = payload.city.lower().strip()
    if payload.date is not None:
        notif.date = payload.date
    if payload.email is not None:
        notif.email = str(payload.email)
    if payload.interval_seconds is not None:
        if payload.interval_seconds < settings.MIN_INTERVAL_SECONDS or payload.interval_seconds > settings.MAX_INTERVAL_SECONDS:
            raise HTTPException(
                status_code=400,
                detail=f"Interval must be between {settings.MIN_INTERVAL_SECONDS}s and {settings.MAX_INTERVAL_SECONDS}s"
            )
        notif.interval_seconds = payload.interval_seconds

    if payload.reset_to_active:
        notif.status = "active"
        notif.last_result_text = "Reset to active: Watching for shows..."
        notif.last_error = None

    notif.updated_at = utc_now()
    db.commit()
    db.refresh(notif)

    db.add(EventLog(
        notification_id=notif.id,
        event_type="edited",
        message="Notification parameters updated."
    ))
    db.commit()
    background_tasks.add_task(trigger_background_sync_safe)

    return notif


@router.post("/{notif_id}/pause", response_model=NotificationResponse)
def pause_notification(notif_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")

    notif.status = "paused"
    notif.last_result_text = "Polling paused by user"
    notif.updated_at = utc_now()
    db.commit()
    db.refresh(notif)

    db.add(EventLog(
        notification_id=notif.id,
        event_type="paused",
        message="Watching paused by user."
    ))
    db.commit()
    background_tasks.add_task(trigger_background_sync_safe)

    return notif


@router.post("/{notif_id}/resume", response_model=NotificationResponse)
def resume_notification(notif_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")

    notif.status = "active"
    notif.last_result_text = "Resumed watching..."
    notif.updated_at = utc_now()
    db.commit()
    db.refresh(notif)

    db.add(EventLog(
        notification_id=notif.id,
        event_type="resumed",
        message="Watching resumed by user."
    ))
    db.commit()
    background_tasks.add_task(trigger_background_sync_safe)

    return notif


@router.delete("/{notif_id}")
def delete_notification(notif_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")

    db.delete(notif)
    db.commit()
    record_tombstone(db, notif_id)
    background_tasks.add_task(trigger_background_sync_safe)
    return {"message": "Notification deleted successfully"}


@router.post("/{notif_id}/check-now", response_model=NotificationResponse)
async def check_notification_now(notif_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")
    updated = await scheduler.poll_notification_now(notif_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Notification not found")
    background_tasks.add_task(trigger_background_sync_safe)
    return updated


@router.get("/{notif_id}/events", response_model=List[EventLogResponse])
def get_notification_events(notif_id: str, db: Session = Depends(get_db)):
    events = db.query(EventLog).filter(EventLog.notification_id == notif_id).order_by(EventLog.created_at.desc()).all()
    return events
