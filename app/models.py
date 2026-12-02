import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional
from zoneinfo import ZoneInfo
from sqlalchemy import Column, String, Integer, DateTime, Text, ForeignKey, Boolean
from sqlalchemy.orm import relationship
from app.db import Base


def generate_uuid() -> str:
    return str(uuid.uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    movie_id = Column(String(100), nullable=False)
    movie_name = Column(String(255), nullable=False)
    language = Column(String(100), nullable=False)
    format = Column(String(100), nullable=False)
    theatre_id = Column(String(100), nullable=False)
    theatre_name = Column(String(255), nullable=False)
    city = Column(String(100), nullable=False)
    date = Column(String(20), nullable=False)  # YYYY-MM-DD
    email = Column(String(255), nullable=False)
    interval_seconds = Column(Integer, nullable=False, default=15)

    # status: active | paused | triggered | expired | error
    status = Column(String(50), nullable=False, default="active")

    created_at = Column(DateTime(timezone=True), default=utc_now)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    last_checked_at = Column(DateTime(timezone=True), nullable=True)
    last_result_text = Column(Text, nullable=True)
    triggered_at = Column(DateTime(timezone=True), nullable=True)
    check_count = Column(Integer, default=0)
    last_error = Column(Text, nullable=True)
    is_checking = Column(Boolean, default=False, nullable=True)

    @property
    def last_checked_ist(self) -> Optional[str]:
        if not self.last_checked_at:
            return None
        dt = self.last_checked_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        try:
            ist = dt.astimezone(ZoneInfo("Asia/Kolkata"))
        except Exception:
            ist = dt.astimezone(timezone(timedelta(hours=5, minutes=30)))
        return ist.strftime("%H:%M:%S")

    events = relationship("EventLog", back_populates="notification", cascade="all, delete-orphan")


class SystemSetting(Base):
    __tablename__ = "settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class EventLog(Base):
    __tablename__ = "event_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    notification_id = Column(String(36), ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False)
    event_type = Column(String(50), nullable=False)  # created, checked, triggered, error, paused, resumed, edited
    message = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    notification = relationship("Notification", back_populates="events")
