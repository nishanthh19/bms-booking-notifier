import asyncio
import logging
from datetime import datetime, timezone, date as dt_date
from typing import Dict, Any, List, Optional
from zoneinfo import ZoneInfo
from sqlalchemy.orm import Session
from app.config import settings
from app.db import SessionLocal
from app.models import Notification, SystemSetting, EventLog, utc_now
from app.bms.client import bms_client
from app.engine.matcher import evaluate_notification
from app.mailer.mailer import mailer

logger = logging.getLogger("bms_scheduler")


class NotificationScheduler:
    def __init__(self):
        self._is_running = False
        self._task: Optional[asyncio.Task] = None
        self._group_last_polled: Dict[str, float] = {}
        self._last_remote_sync: float = 0.0
        self._lock = asyncio.Lock()

    def get_global_default_interval(self, db: Session) -> int:
        setting = db.query(SystemSetting).filter(SystemSetting.key == "default_interval_seconds").first()
        if setting:
            try:
                val = int(setting.value)
                return max(settings.MIN_INTERVAL_SECONDS, min(settings.MAX_INTERVAL_SECONDS, val))
            except ValueError:
                pass
        return settings.DEFAULT_INTERVAL_SECONDS

    def set_global_default_interval(self, db: Session, interval: int):
        val = max(settings.MIN_INTERVAL_SECONDS, min(settings.MAX_INTERVAL_SECONDS, interval))
        setting = db.query(SystemSetting).filter(SystemSetting.key == "default_interval_seconds").first()
        if not setting:
            setting = SystemSetting(key="default_interval_seconds", value=str(val))
            db.add(setting)
        else:
            setting.value = str(val)
        db.commit()

    async def start(self):
        if self._is_running:
            return
        self._is_running = True
        self._task = asyncio.create_task(self._supervisor_loop())
        logger.info("NotificationScheduler supervisor loop started.")

    async def stop(self):
        self._is_running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("NotificationScheduler supervisor loop stopped.")

    async def _supervisor_loop(self):
        """Main loop that evaluates active notification groups."""
        while self._is_running:
            try:
                await self._process_cycle()
                if settings.SYNC_REMOTE_URL:
                    now_ts = asyncio.get_event_loop().time()
                    if (now_ts - self._last_remote_sync) >= 15.0:
                        self._last_remote_sync = now_ts
                        from app.api.sync import sync_with_remote
                        try:
                            await sync_with_remote()
                        except Exception as sync_err:
                            logger.debug(f"Background remote sync skipped/failed: {sync_err}")
            except Exception as e:
                logger.error(f"Error in scheduler cycle: {e}", exc_info=True)

            # Sleep short quantum (1 second) to react promptly to shortest interval
            await asyncio.sleep(1.0)

    async def _process_cycle(self):
        now_utc = utc_now()
        today_str = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d")

        db: Session = SessionLocal()
        try:
            # 1. Auto-expire passed notifications
            expired_notifs = db.query(Notification).filter(
                Notification.status == "active",
                Notification.date < today_str
            ).all()

            for exp in expired_notifs:
                exp.status = "expired"
                exp.last_result_text = f"Expired: Show date {exp.date} has passed."
                exp.updated_at = now_utc
                db.add(EventLog(
                    notification_id=exp.id,
                    event_type="expired",
                    message="Notification expired as show date has passed."
                ))
            if expired_notifs:
                db.commit()

            # 2. Query all remaining active notifications
            active_notifs = db.query(Notification).filter(Notification.status == "active").all()
            if not active_notifs:
                return

            # 3. Group active notifications by (city, movie_id, date)
            groups: Dict[str, List[Notification]] = {}
            group_min_intervals: Dict[str, int] = {}

            for n in active_notifs:
                g_key = f"{n.city.lower().strip()}:{n.movie_id.strip()}:{n.date.strip()}"
                if g_key not in groups:
                    groups[g_key] = []
                    group_min_intervals[g_key] = n.interval_seconds or settings.DEFAULT_INTERVAL_SECONDS
                groups[g_key].append(n)
                if n.interval_seconds and n.interval_seconds < group_min_intervals[g_key]:
                    group_min_intervals[g_key] = n.interval_seconds

            # 4. Check which groups are due for polling
            now_ts = asyncio.get_event_loop().time()
            due_groups = []

            for g_key, notif_list in groups.items():
                min_interval = group_min_intervals[g_key]
                last_polled = self._group_last_polled.get(g_key, 0)
                if (now_ts - last_polled) >= min_interval:
                    due_groups.append((g_key, notif_list))

            if not due_groups:
                return

            # 5. Process due groups concurrently using asyncio.gather with error isolation
            tasks = [self._poll_group(g_key, notif_list) for g_key, notif_list in due_groups]
            await asyncio.gather(*tasks, return_exceptions=True)

        finally:
            db.close()

    async def _poll_group(self, g_key: str, notifs: List[Notification]):
        """Polls BMS for one (city, movie_id, date) group and evaluates all notifications."""
        self._group_last_polled[g_key] = asyncio.get_event_loop().time()

        # Mark is_checking = True in DB so UI displays loading state during check
        db_init: Session = SessionLocal()
        try:
            for n_snap in notifs:
                row = db_init.query(Notification).filter(Notification.id == n_snap.id).first()
                if row and row.status == "active":
                    row.is_checking = True
            db_init.commit()
        except Exception as e:
            logger.warning(f"Error marking is_checking in DB: {e}")
            db_init.rollback()
        finally:
            db_init.close()

        parts = g_key.split(":")
        city, movie_id, show_date = parts[0], parts[1], parts[2]

        distinct_theatres = list({n.theatre_id for n in notifs if n.theatre_id})
        movie_name = notifs[0].movie_name if notifs else None

        showtimes_data = {"booking_open": False, "theatres": []}
        fetch_error: Optional[str] = None
        try:
            if distinct_theatres:
                for tid in distinct_theatres:
                    t_data = await asyncio.wait_for(
                        bms_client.get_showtimes(city, movie_id, show_date, theatre_id=tid, movie_name=movie_name),
                        timeout=25.0
                    )
                    if t_data.get("booking_open"):
                        showtimes_data["booking_open"] = True
                        showtimes_data["theatres"].extend(t_data.get("theatres", []))
            else:
                showtimes_data = await asyncio.wait_for(
                    bms_client.get_showtimes(city, movie_id, show_date, movie_name=movie_name),
                    timeout=25.0
                )
        except Exception as e:
            fetch_error = str(e) or "Request timed out"
            logger.warning(f"Failed to fetch showtimes for group {g_key}: {fetch_error}")

        # Evaluate each notification in the group with DB session
        db: Session = SessionLocal()
        try:
            for n_snapshot in notifs:
                # Reload notification to ensure fresh status and concurrency safety
                n = db.query(Notification).filter(Notification.id == n_snapshot.id).first()
                if not n or n.status != "active":
                    continue

                n.is_checking = False
                n.check_count = (n.check_count or 0) + 1
                n.last_checked_at = utc_now()
                n.updated_at = utc_now()

                if fetch_error and not showtimes_data.get("booking_open"):
                    n.last_error = fetch_error[:240]
                    n.last_result_text = f"Check error (retrying): {fetch_error[:120]}"
                    db.add(EventLog(
                        notification_id=n.id,
                        event_type="error",
                        message=f"BMS fetch error: {fetch_error[:240]}"
                    ))
                    db.commit()
                    continue

                n.last_error = None
                is_matched, matched_shows, reason = evaluate_notification(n, showtimes_data)
                n.last_result_text = reason

                if is_matched:
                    logger.info(f"Notification {n.id} satisfied! Sending email to {n.email}...")
                    
                    # Direct link to BMS
                    booking_link = matched_shows[0].get("booking_url") if matched_shows else "https://in.bookmyshow.com"

                    # Send email immediately
                    send_ok = await mailer.send_booking_open_notification(
                        recipient=n.email,
                        movie_name=n.movie_name,
                        theatre_name=n.theatre_name,
                        date=n.date,
                        language=n.language,
                        format_name=n.format,
                        matched_shows=matched_shows,
                        direct_link=booking_link
                    )

                    if send_ok or not settings.is_smtp_configured:
                        # Mark triggered in DB transaction
                        n.status = "triggered"
                        n.triggered_at = utc_now()
                        db.add(EventLog(
                            notification_id=n.id,
                            event_type="triggered",
                            message=f"Booking opened! Matched {len(matched_shows)} show(s). Email delivered to {n.email}."
                        ))
                        logger.info(f"Notification {n.id} marked as TRIGGERED.")
                    else:
                        n.last_error = "Email delivery failed after 3 attempts. Will retry next cycle."
                        db.add(EventLog(
                            notification_id=n.id,
                            event_type="error",
                            message=f"Show matched but email send failed for {n.email}."
                        ))
                else:
                    db.add(EventLog(
                        notification_id=n.id,
                        event_type="checked",
                        message=f"Polled BMS. Result: {reason}"
                    ))

                db.commit()

        except Exception as err:
            logger.error(f"Error evaluating group {g_key}: {err}", exc_info=True)
            db.rollback()
        finally:
            try:
                for n_snap in notifs:
                    row = db.query(Notification).filter(Notification.id == n_snap.id).first()
                    if row and row.is_checking:
                        row.is_checking = False
                db.commit()
            except Exception:
                pass
            db.close()

        if settings.SYNC_REMOTE_URL:
            from app.api.sync import trigger_background_sync_safe
            asyncio.create_task(trigger_background_sync_safe())

    async def poll_notification_now(self, notif_id: str) -> Optional[Notification]:
        """Triggers an immediate poll for a specific active notification."""
        db: Session = SessionLocal()
        try:
            n = db.query(Notification).filter(Notification.id == notif_id).first()
            if not n:
                return None
            if n.status != "active":
                n.status = "active"
                db.commit()
            g_key = f"{n.city.lower().strip()}:{n.movie_id.strip()}:{n.date.strip()}"
            snapshot = [n]
        finally:
            db.close()

        await self._poll_group(g_key, snapshot)

        db2: Session = SessionLocal()
        try:
            return db2.query(Notification).filter(Notification.id == notif_id).first()
        finally:
            db2.close()


scheduler = NotificationScheduler()
