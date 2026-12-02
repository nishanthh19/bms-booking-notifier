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


def test_catalog_cache_sync_and_fallback(monkeypatch):
    from app.bms.client import bms_client
    from app.bms.session import session_manager

    now_iso = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    test_city = f"ztestcity-{uuid.uuid4().hex[:6]}"

    with TestClient(app) as client:
        login_res = client.post(
            "/api/auth/login",
            json={"username": settings.AUTH_USERNAME, "password": settings.AUTH_PASSWORD},
        )
        assert login_res.status_code == 200

        # 1. Push synced theatres & movies via /api/sync/merge
        res_merge = client.post(
            "/api/sync/merge",
            json={
                "notifications": [],
                "deleted_ids": {},
                "catalog_cache": {
                    "theatres": {
                        test_city: {
                            "updated_at": now_iso,
                            "data": [
                                {"id": "ZT01", "name": "Z Test Multiplex", "area": "Center", "city": test_city}
                            ],
                        }
                    },
                    "theatre_movies": {
                        f"{test_city}:ZT01": {
                            "updated_at": now_iso,
                            "data": {
                                "now_showing_at_theatre": [
                                    {"id": "ETZT01", "name": "Z Test Film", "status": "now_showing", "languages": ["Tamil"], "formats": ["2D"]}
                                ],
                                "upcoming_in_city": [],
                            },
                        }
                    },
                },
            },
        )
        assert res_merge.status_code == 200

        # 2. Simulate Cloudflare/HTML 403 block on live Playwright & httpx
        monkeypatch.setattr(settings, "MOCK_BMS", False)
        bms_client._cache_cities = None
        bms_client._cache_theatres.pop(test_city, None)
        bms_client._cache_theatre_movies.pop(f"{test_city}:ZT01", None)

        async def fake_eval(*args, **kwargs):
            raise RuntimeError("BookMyShow blocked access (HTTP 403)")

        class FakeBlockedHTTP:
            async def get(self, *args, **kwargs):
                class R:
                    status_code = 403
                    def json(self):
                        raise ValueError("blocked")
                return R()

        async def fake_get_http():
            return FakeBlockedHTTP()

        async def fake_get_session():
            return {"headers": {}, "cookies": {}}

        monkeypatch.setattr(session_manager, "evaluate_in_page", fake_eval)
        monkeypatch.setattr(session_manager, "get_session", fake_get_session)
        monkeypatch.setattr(bms_client, "get_http_client", fake_get_http)

        # Cities falls back cleanly instead of throwing 502 / SyntaxError
        res_cities = client.get("/api/catalog/cities?refresh=true")
        assert res_cities.status_code == 200
        c_data = res_cities.json()
        assert len(c_data["data"]) >= 10
        assert c_data["metadata"]["source"] in ("synced_cache", "cached_fallback")

        # Theatres & theatre_movies fall back cleanly to synced_cache
        res_th = client.get(f"/api/catalog/theatres?city={test_city}&refresh=true")
        assert res_th.status_code == 200
        assert res_th.json()["data"][0]["id"] == "ZT01"
        assert res_th.json()["metadata"]["source"] == "synced_cache"

        res_mv = client.get(f"/api/catalog/movies?city={test_city}&theatre_id=ZT01&refresh=true")
        assert res_mv.status_code == 200
        assert res_mv.json()["data"]["now_showing_at_theatre"][0]["name"] == "Z Test Film"
        assert res_mv.json()["metadata"]["source"] == "synced_cache"

