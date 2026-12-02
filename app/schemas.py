from datetime import datetime
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, EmailStr, Field, ConfigDict


# Catalog Metadata
class CatalogMetadata(BaseModel):
    source: str
    fetched_at: str
    city: Optional[str] = None
    region_code: Optional[str] = None
    theatre_id: Optional[str] = None
    request_url: Optional[str] = None


# Catalog Schemas
class CityItem(BaseModel):
    code: str
    name: str
    slug: str
    is_top: bool = False


class CitiesResponse(BaseModel):
    data: List[CityItem]
    metadata: CatalogMetadata


class MovieItem(BaseModel):
    id: str
    name: str
    status: str  # "now_showing" | "upcoming"
    release_date: Optional[str] = None
    event_ids: List[str] = []
    languages: List[str] = []
    formats: List[str] = []
    formats_by_language: Dict[str, List[str]] = {}
    event_ids_by_option: Dict[str, str] = {}
    poster: Optional[str] = None
    genres: Optional[str] = None
    tag: Optional[str] = None
    booking_open: Optional[bool] = True


class MoviesGrouped(BaseModel):
    now_showing_at_theatre: List[MovieItem] = []
    upcoming_in_city: List[MovieItem] = []


class MoviesGroupedResponse(BaseModel):
    data: MoviesGrouped
    metadata: CatalogMetadata


class MovieOption(BaseModel):
    languages: List[str]
    formats: List[str]
    formats_by_language: Dict[str, List[str]] = {}
    event_ids_by_option: Dict[str, str] = {}
    release_date: Optional[str] = None
    poster: Optional[str] = None
    genres: Optional[str] = None
    metadata_unpublished: bool = False


class TheatreItem(BaseModel):
    id: str
    name: str
    area: Optional[str] = ""
    city: Optional[str] = ""


class TheatresResponse(BaseModel):
    data: List[TheatreItem]
    metadata: CatalogMetadata


class DateItem(BaseModel):
    date: str  # YYYY-MM-DD
    label: str  # e.g., "Mon, 16 Nov"


# Notification Schemas
class NotificationCreate(BaseModel):
    movie_id: str
    movie_name: str
    language: str
    format: str
    theatre_id: str
    theatre_name: str
    city: str
    date: str  # YYYY-MM-DD
    email: EmailStr
    interval_seconds: Optional[int] = Field(default=None, ge=5, le=3600)


class NotificationUpdate(BaseModel):
    movie_id: Optional[str] = None
    movie_name: Optional[str] = None
    language: Optional[str] = None
    format: Optional[str] = None
    theatre_id: Optional[str] = None
    theatre_name: Optional[str] = None
    city: Optional[str] = None
    date: Optional[str] = None
    email: Optional[EmailStr] = None
    interval_seconds: Optional[int] = Field(default=None, ge=5, le=3600)
    reset_to_active: Optional[bool] = False


class EventLogResponse(BaseModel):
    id: int
    event_type: str
    message: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class NotificationResponse(BaseModel):
    id: str
    movie_id: str
    movie_name: str
    language: str
    format: str
    theatre_id: str
    theatre_name: str
    city: str
    date: str
    email: str
    interval_seconds: int
    status: str
    created_at: datetime
    updated_at: datetime
    last_checked_at: Optional[datetime] = None
    last_result_text: Optional[str] = None
    triggered_at: Optional[datetime] = None
    check_count: int = 0
    last_error: Optional[str] = None
    is_checking: Optional[bool] = False
    last_checked_ist: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


# System Schemas
class SettingUpdate(BaseModel):
    default_interval_seconds: int = Field(ge=5, le=3600)


class SettingResponse(BaseModel):
    default_interval_seconds: int
    min_interval_seconds: int
    max_interval_seconds: int
    default_city: str
    is_smtp_configured: bool
    mock_bms: bool


class TestEmailRequest(BaseModel):
    to: EmailStr


class ScraperStatusResponse(BaseModel):
    is_healthy: bool
    consecutive_failures: int
    last_success_at: Optional[datetime] = None
    last_failure_at: Optional[datetime] = None
    last_error_message: Optional[str] = None
    session_active: bool
