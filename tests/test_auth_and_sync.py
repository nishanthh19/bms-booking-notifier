import uuid
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


def test_health_public_and_api_protected():
    with TestClient(app) as client:
        res_health = client.get("/api/health")
        assert res_health.status_code == 200
        assert res_health.json()["status"] == "healthy"

        res_me = client.get("/api/auth/me")
        assert res_me.status_code == 200
        assert res_me.json()["authenticated"] is False

        for route in ["/api/notifications", "/api/catalog/cities", "/api/settings"]:
            res = client.get(route)
            assert res.status_code == 401, f"Expected 401 on {route}, got {res.status_code}"


def test_single_account_login_and_logout():
    with TestClient(app) as client:
        # Wrong credentials rejected
        bad_res = client.post(
            "/api/auth/login",
            json={"username": settings.AUTH_USERNAME, "password": "wrong-password"},
        )
        assert bad_res.status_code == 401

        bad_user = client.post(
            "/api/auth/login",
            json={"username": "other-user", "password": settings.AUTH_PASSWORD},
        )
        assert bad_user.status_code == 401

        # Valid single-account login succeeds and sets cookie
        ok_res = client.post(
            "/api/auth/login",
            json={"username": settings.AUTH_USERNAME, "password": settings.AUTH_PASSWORD},
        )
        assert ok_res.status_code == 200
        assert ok_res.json()["username"] == settings.AUTH_USERNAME
        assert "bms_session" in ok_res.cookies

        me_res = client.get("/api/auth/me")
        assert me_res.status_code == 200
        assert me_res.json()["authenticated"] is True
        assert me_res.json()["username"] == settings.AUTH_USERNAME

        notifs_res = client.get("/api/notifications")
        assert notifs_res.status_code == 200

        # Logout clears session
        out_res = client.post("/api/auth/logout")
        assert out_res.status_code == 200
        assert client.get("/api/notifications").status_code == 401


def test_sync_merge_insert_update_and_tombstones():
    test_id = f"sync-test-{uuid.uuid4()}"
    deleted_id = f"sync-del-{uuid.uuid4()}"
    now = datetime.now(timezone.utc)
    t_old = (now - timedelta(minutes=10)).isoformat()
    t_new = (now + timedelta(minutes=1)).isoformat()
    t_del = (now + timedelta(minutes=2)).isoformat()

    with TestClient(app) as client:
        login_res = client.post(
            "/api/auth/login",
            json={"username": settings.AUTH_USERNAME, "password": settings.AUTH_PASSWORD},
        )
        assert login_res.status_code == 200

        try:
            # 1. Insert two watchers via merge
            merge_1 = client.post(
                "/api/sync/merge",
                json={
                    "notifications": [
                        {
                            "id": test_id,
                            "movie_id": "ET999001",
                            "movie_name": "Sync Test Movie",
                            "language": "Tamil",
                            "format": "2D",
                            "theatre_id": "TH01",
                            "theatre_name": "Sync Test Cinema",
                            "city": "chennai",
                            "date": "2026-12-25",
                            "email": "test@example.com",
                            "interval_seconds": 30,
                            "status": "active",
                            "created_at": t_old,
                            "updated_at": t_old,
                            "check_count": 1,
                        },
                        {
                            "id": deleted_id,
                            "movie_id": "ET999002",
                            "movie_name": "To Be Deleted Movie",
                            "language": "English",
                            "format": "IMAX 2D",
                            "theatre_id": "TH02",
                            "theatre_name": "Delete Test Cinema",
                            "city": "chennai",
                            "date": "2026-12-25",
                            "email": "test@example.com",
                            "interval_seconds": 30,
                            "status": "active",
                            "created_at": t_old,
                            "updated_at": t_old,
                            "check_count": 0,
                        },
                    ],
                    "deleted_ids": {},
                },
            )
            assert merge_1.status_code == 200
            assert merge_1.json()["stats"]["inserted"] == 2

            # 2. Newer incoming state updates status & check_count; tombstone removes deleted_id
            merge_2 = client.post(
                "/api/sync/merge",
                json={
                    "notifications": [
                        {
                            "id": test_id,
                            "movie_id": "ET999001",
                            "movie_name": "Sync Test Movie",
                            "language": "Tamil",
                            "format": "2D",
                            "theatre_id": "TH01",
                            "theatre_name": "Sync Test Cinema",
                            "city": "chennai",
                            "date": "2026-12-25",
                            "email": "test@example.com",
                            "interval_seconds": 30,
                            "status": "paused",
                            "created_at": t_old,
                            "updated_at": t_new,
                            "check_count": 5,
                        },
                        {
                            "id": deleted_id,
                            "movie_id": "ET999002",
                            "movie_name": "To Be Deleted Movie",
                            "language": "English",
                            "format": "IMAX 2D",
                            "theatre_id": "TH02",
                            "theatre_name": "Delete Test Cinema",
                            "city": "chennai",
                            "date": "2026-12-25",
                            "email": "test@example.com",
                            "interval_seconds": 30,
                            "status": "active",
                            "created_at": t_old,
                            "updated_at": t_old,
                        },
                    ],
                    "deleted_ids": {deleted_id: t_del},
                },
            )
            assert merge_2.status_code == 200
            stats = merge_2.json()["stats"]
            assert stats["updated"] == 1
            assert stats["deleted"] == 1

            state_res = client.get("/api/sync/state")
            assert state_res.status_code == 200
            state = state_res.json()
            ids = {n["id"]: n for n in state["notifications"]}
            assert test_id in ids
            assert ids[test_id]["status"] == "paused"
            assert ids[test_id]["check_count"] == 5
            assert deleted_id not in ids
            assert deleted_id in state["deleted_ids"]
        finally:
            client.delete(f"/api/notifications/{test_id}")
            client.delete(f"/api/notifications/{deleted_id}")
