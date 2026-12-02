import asyncio
import base64
import json
import logging
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.auth import require_auth
from app.bms.catalog_cache import load_catalog_cache, merge_catalog_cache, save_catalog_cache
from app.config import settings
from app.db import SessionLocal, get_db
from app.models import EventLog, Notification, SystemSetting, utc_now

logger = logging.getLogger("bms_sync")
_sync_lock = asyncio.Lock()

router = APIRouter(prefix="/api/sync", tags=["sync"], dependencies=[Depends(require_auth)])

TOMBSTONE_KEY = "sync_deleted_ids"


def _parse_dt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _to_iso(dt: Optional[datetime]) -> Optional[str]:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def get_tombstones(db: Session) -> Dict[str, str]:
    row = db.query(SystemSetting).filter(SystemSetting.key == TOMBSTONE_KEY).first()
    if not row or not row.value:
        return {}
    try:
        data = json.loads(row.value)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_tombstones(db: Session, tombstones: Dict[str, str]):
    # Keep at most 500 recent deletions to bound size
    if len(tombstones) > 500:
        sorted_items = sorted(tombstones.items(), key=lambda kv: kv[1], reverse=True)[:500]
        tombstones = dict(sorted_items)
    row = db.query(SystemSetting).filter(SystemSetting.key == TOMBSTONE_KEY).first()
    val = json.dumps(tombstones)
    if not row:
        db.add(SystemSetting(key=TOMBSTONE_KEY, value=val))
    else:
        row.value = val
    db.commit()


def record_tombstone(db: Session, notif_id: str):
    tombstones = get_tombstones(db)
    tombstones[notif_id] = utc_now().isoformat()
    save_tombstones(db, tombstones)


def serialize_notification(n: Notification) -> Dict[str, Any]:
    return {
        "id": n.id,
        "movie_id": n.movie_id,
        "movie_name": n.movie_name,
        "language": n.language,
        "format": n.format,
        "theatre_id": n.theatre_id,
        "theatre_name": n.theatre_name,
        "city": n.city,
        "date": n.date,
        "email": n.email,
        "interval_seconds": n.interval_seconds,
        "status": n.status,
        "created_at": _to_iso(n.created_at),
        "updated_at": _to_iso(n.updated_at),
        "last_checked_at": _to_iso(n.last_checked_at),
        "last_result_text": n.last_result_text,
        "triggered_at": _to_iso(n.triggered_at),
        "check_count": n.check_count or 0,
        "last_error": n.last_error,
    }


def export_sync_payload(db: Session) -> Dict[str, Any]:
    notifs = db.query(Notification).all()
    tombstones = get_tombstones(db)
    catalog_cache = load_catalog_cache(db)
    return {
        "notifications": [serialize_notification(n) for n in notifs],
        "deleted_ids": tombstones,
        "catalog_cache": catalog_cache,
    }


def merge_sync_payload(db: Session, payload: Dict[str, Any]) -> Dict[str, int]:
    incoming_notifs: List[Dict[str, Any]] = payload.get("notifications") or []
    incoming_deleted: Dict[str, str] = payload.get("deleted_ids") or {}

    tombstones = get_tombstones(db)
    for tid, del_iso in incoming_deleted.items():
        cur_del = _parse_dt(tombstones.get(tid))
        inc_del = _parse_dt(del_iso)
        if inc_del and (not cur_del or inc_del > cur_del):
            tombstones[tid] = del_iso

    inserted = 0
    updated = 0
    deleted = 0

    # Apply tombstones to local rows
    for tid, del_iso in tombstones.items():
        del_dt = _parse_dt(del_iso)
        local_row = db.query(Notification).filter(Notification.id == tid).first()
        if local_row and del_dt:
            local_upd = local_row.updated_at or local_row.created_at
            if local_upd and local_upd.tzinfo is None:
                local_upd = local_upd.replace(tzinfo=timezone.utc)
            if not local_upd or del_dt >= local_upd:
                db.delete(local_row)
                deleted += 1

    # Merge incoming notifications
    for item in incoming_notifs:
        nid = item.get("id")
        if not nid:
            continue

        inc_upd = _parse_dt(item.get("updated_at")) or _parse_dt(item.get("created_at")) or utc_now()
        del_dt = _parse_dt(tombstones.get(nid))
        if del_dt and del_dt >= inc_upd:
            continue

        existing = db.query(Notification).filter(Notification.id == nid).first()
        if not existing:
            new_row = Notification(
                id=nid,
                movie_id=item["movie_id"],
                movie_name=item["movie_name"],
                language=item["language"],
                format=item["format"],
                theatre_id=item["theatre_id"],
                theatre_name=item["theatre_name"],
                city=item["city"],
                date=item["date"],
                email=item["email"],
                interval_seconds=item.get("interval_seconds", 15),
                status=item.get("status", "active"),
                created_at=_parse_dt(item.get("created_at")) or utc_now(),
                updated_at=inc_upd,
                last_checked_at=_parse_dt(item.get("last_checked_at")),
                last_result_text=item.get("last_result_text"),
                triggered_at=_parse_dt(item.get("triggered_at")),
                check_count=item.get("check_count", 0),
                last_error=item.get("last_error"),
                is_checking=False,
            )
            db.add(new_row)
            db.add(EventLog(
                notification_id=nid,
                event_type="synced",
                message="Synced watcher from peer instance."
            ))
            inserted += 1
        else:
            local_upd = existing.updated_at or existing.created_at
            if local_upd and local_upd.tzinfo is None:
                local_upd = local_upd.replace(tzinfo=timezone.utc)
            if not local_upd or inc_upd > local_upd:
                existing.movie_id = item["movie_id"]
                existing.movie_name = item["movie_name"]
                existing.language = item["language"]
                existing.format = item["format"]
                existing.theatre_id = item["theatre_id"]
                existing.theatre_name = item["theatre_name"]
                existing.city = item["city"]
                existing.date = item["date"]
                existing.email = item["email"]
                existing.interval_seconds = item.get("interval_seconds", existing.interval_seconds)
                existing.status = item.get("status", existing.status)
                existing.updated_at = inc_upd
                existing.last_checked_at = _parse_dt(item.get("last_checked_at"))
                existing.last_result_text = item.get("last_result_text")
                existing.triggered_at = _parse_dt(item.get("triggered_at"))
                existing.check_count = max(existing.check_count or 0, item.get("check_count", 0))
                existing.last_error = item.get("last_error")
                updated += 1

    db.commit()
    save_tombstones(db, tombstones)

    incoming_catalog = payload.get("catalog_cache")
    if isinstance(incoming_catalog, dict) and incoming_catalog:
        local_catalog = load_catalog_cache(db)
        merged_catalog, cat_changed = merge_catalog_cache(local_catalog, incoming_catalog)
        if cat_changed:
            save_catalog_cache(merged_catalog, db)

    return {"inserted": inserted, "updated": updated, "deleted": deleted}


class SyncMergeRequest(BaseModel):
    notifications: List[Dict[str, Any]] = []
    deleted_ids: Dict[str, str] = {}
    catalog_cache: Dict[str, Any] = {}


class SyncNowRequest(BaseModel):
    remote_url: Optional[str] = None


@router.get("/state")
def get_sync_state(db: Session = Depends(get_db)):
    return export_sync_payload(db)


@router.post("/merge")
def post_sync_merge(payload: SyncMergeRequest, db: Session = Depends(get_db)):
    stats = merge_sync_payload(db, payload.model_dump())
    return {
        "stats": stats,
        "state": export_sync_payload(db),
    }


async def sync_with_remote(remote_url: Optional[str] = None) -> Dict[str, Any]:
    target = (remote_url or settings.SYNC_REMOTE_URL or "").strip().rstrip("/")
    if not target:
        raise ValueError("No SYNC_REMOTE_URL configured.")

    pair = f"{settings.AUTH_USERNAME}:{settings.AUTH_PASSWORD}".encode("utf-8")
    b64 = base64.b64encode(pair).decode("ascii")
    headers = {
        "Authorization": f"Basic {b64}",
        "Content-Type": "application/json",
    }

    async with _sync_lock:
        db = SessionLocal()
        try:
            local_payload = export_sync_payload(db)
        finally:
            db.close()

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(f"{target}/api/sync/merge", headers=headers, json=local_payload)
            resp.raise_for_status()
            data = resp.json()

        remote_state = data.get("state") or {}
        db2 = SessionLocal()
        try:
            local_stats = merge_sync_payload(db2, remote_state)
        finally:
            db2.close()

    return {
        "remote_url": target,
        "remote_stats": data.get("stats", {}),
        "local_stats": local_stats,
    }


async def trigger_background_sync_safe():
    """Best-effort async sync hook after mutations or polls when SYNC_REMOTE_URL is set."""
    if not settings.SYNC_REMOTE_URL or "pytest" in sys.modules or os.environ.get("TESTING") == "1":
        return
    try:
        await sync_with_remote()
    except Exception as e:
        logger.debug(f"Background sync skipped/failed: {e}")


@router.post("/now")
async def trigger_sync_now(payload: Optional[SyncNowRequest] = None):
    target = (payload.remote_url if payload and payload.remote_url else settings.SYNC_REMOTE_URL)
    if not target:
        raise HTTPException(status_code=400, detail="Remote URL is required for sync.")
    try:
        result = await sync_with_remote(target)
        return result
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=f"Remote sync rejected: {e.response.text[:200]}")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not sync with {target}: {e}")
