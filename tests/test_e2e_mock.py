import asyncio
from datetime import date as dt_date, timedelta
import pytest
from unittest.mock import patch, AsyncMock
from fastapi.testclient import TestClient
from app.main import app
from app.db import init_db, SessionLocal
from app.models import Notification, EventLog
from app.config import settings
from app.engine.scheduler import scheduler
from app.bms.client import bms_client


@pytest.fixture(autouse=True)
def setup_test_env():
    # Force mock mode for test
    orig_mock = settings.MOCK_BMS
    settings.MOCK_BMS = True
    bms_client._mock_poll_counts.clear()
    init_db()
    yield
    # Cleanup DB
    db = SessionLocal()
    db.query(EventLog).delete()
    db.query(Notification).delete()
    db.commit()
    db.close()
    settings.MOCK_BMS = orig_mock


def _login_client(client):
    from app.config import settings
    login_res = client.post(
        "/api/auth/login",
        json={"username": settings.AUTH_USERNAME, "password": settings.AUTH_PASSWORD},
    )
    assert login_res.status_code == 200


def test_e2e_api_catalog():
    with TestClient(app) as client:
        _login_client(client)
        # 1. Cities
        res = client.get("/api/catalog/cities")
        assert res.status_code == 200
        cities_json = res.json()
        cities = cities_json.get("data", cities_json)
        assert len(cities) > 0
        assert any(c["slug"] == "bengaluru" for c in cities)

        # 2. Theatres for City (Must never be empty for valid city!)
        res_theatres = client.get("/api/catalog/theatres?city=bengaluru")
        assert res_theatres.status_code == 200
        theatres_json = res_theatres.json()
        theatres = theatres_json.get("data", theatres_json)
        assert len(theatres) > 0
        theatre_id = theatres[0]["id"]
        assert theatre_id != ""

        # 3. Movies for City & Theatre (Grouped: now_showing_at_theatre & upcoming_in_city)
        res_movies = client.get(f"/api/catalog/movies?city=bengaluru&theatre_id={theatre_id}")
        assert res_movies.status_code == 200
        movies_json = res_movies.json()
        grouped_movies = movies_json.get("data", movies_json)
        assert "now_showing_at_theatre" in grouped_movies
        assert "upcoming_in_city" in grouped_movies

        now_showing = grouped_movies["now_showing_at_theatre"]
        upcoming = grouped_movies["upcoming_in_city"]
        assert len(now_showing) > 0
        assert len(upcoming) > 0

        # Check upcoming tag
        assert upcoming[0]["booking_open"] is False
        assert upcoming[0]["tag"] == "Booking not open yet"

        # 4. Movie options for selected movie & theatre
        movie_id = now_showing[0]["id"]
        res_opts = client.get(f"/api/catalog/movies/{movie_id}/options?city=bengaluru&theatre_id={theatre_id}")
        assert res_opts.status_code == 200
        options = res_opts.json()
        assert len(options["languages"]) > 0
        assert len(options["formats"]) > 0

        # 5. Dates
        res_dates = client.get(f"/api/catalog/dates?city=bengaluru&theatre_id={theatre_id}")
        assert res_dates.status_code == 200
        dates = res_dates.json()
        assert len(dates) == 14


@pytest.mark.asyncio
async def test_e2e_notification_lifecycle_and_trigger():
    with TestClient(app) as client:
        _login_client(client)
        # Create notification
        target_date = (dt_date.today() + timedelta(days=2)).strftime("%Y-%m-%d")
        payload = {
            "city": "bengaluru",
            "movie_id": "ET00521157",
            "movie_name": "DNK",
            "language": "Telugu",
            "format": "IMAX 2D",
            "theatre_id": "PVVC",
            "theatre_name": "PVR: Vega City, Bannerghatta Road",
            "date": target_date,
            "email": "moviegoer@example.com",
            "interval_seconds": 5
        }
        res = client.post("/api/notifications", json=payload)
        assert res.status_code == 200
        notif_data = res.json()
        notif_id = notif_data["id"]
        assert notif_data["status"] == "active"

        # Mock email send so network send is not attempted
        with patch("app.mailer.mailer.mailer.send_booking_open_notification", new_callable=AsyncMock) as mock_mail:
            mock_mail.return_value = True

            # Poll cycle 1: In Mock Mode, poll #1 returns "not open"
            await scheduler._process_cycle()

            db = SessionLocal()
            n1 = db.query(Notification).filter(Notification.id == notif_id).first()
            assert n1.status == "active"
            assert n1.check_count == 1
            assert "not yet open" in n1.last_result_text.lower()
            assert mock_mail.call_count == 0
            db.close()

            # Poll cycle 2: In Mock Mode, poll #2 returns "open" with matched IMAX 2D Telugu shows!
            # Reset last polled time so it is due immediately
            scheduler._group_last_polled.clear()
            await scheduler._process_cycle()

            db = SessionLocal()
            n2 = db.query(Notification).filter(Notification.id == notif_id).first()
            assert n2.status == "triggered"
            assert n2.triggered_at is not None
            assert n2.check_count == 2
            assert "Found 2 bookable show(s)" in n2.last_result_text
            assert mock_mail.call_count == 1
            db.close()

            # Verify Events log
            res_events = client.get(f"/api/notifications/{notif_id}/events")
            assert res_events.status_code == 200
            events = res_events.json()
            event_types = [e["event_type"] for e in events]
            assert "created" in event_types
            assert "checked" in event_types
            assert "triggered" in event_types

            # Verify Pause / Resume / Edit / Delete
            res_edit = client.put(f"/api/notifications/{notif_id}", json={
                "interval_seconds": 20,
                "reset_to_active": True
            })
            assert res_edit.status_code == 200
            assert res_edit.json()["interval_seconds"] == 20
            assert res_edit.json()["status"] == "active"

            res_pause = client.post(f"/api/notifications/{notif_id}/pause")
            assert res_pause.status_code == 200
            assert res_pause.json()["status"] == "paused"

            res_resume = client.post(f"/api/notifications/{notif_id}/resume")
            assert res_resume.status_code == 200
            assert res_resume.json()["status"] == "active"

            res_del = client.delete(f"/api/notifications/{notif_id}")
            assert res_del.status_code == 200
