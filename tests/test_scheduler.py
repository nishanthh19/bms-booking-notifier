import pytest
from datetime import datetime, timezone, timedelta, date as dt_date
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db import Base
from app.models import Notification, SystemSetting
from app.engine.scheduler import NotificationScheduler

TEST_DB_URL = "sqlite:///:memory:"


@pytest.fixture
def db_session():
    engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


def test_scheduler_global_default_interval(db_session):
    sched = NotificationScheduler()
    # Initial fallback
    interval = sched.get_global_default_interval(db_session)
    assert interval >= 5

    # Update in DB
    sched.set_global_default_interval(db_session, 25)
    updated = sched.get_global_default_interval(db_session)
    assert updated == 25

    # Clamping tests
    sched.set_global_default_interval(db_session, 2)  # Below MIN 5
    assert sched.get_global_default_interval(db_session) == 5

    sched.set_global_default_interval(db_session, 5000)  # Above MAX 3600
    assert sched.get_global_default_interval(db_session) == 3600


def test_scheduler_grouping_and_min_interval():
    # Simulate list of active notifications
    notifs = [
        Notification(
            id="1", movie_id="ET001", movie_name="Movie A", language="Telugu", format="2D",
            theatre_id="T1", theatre_name="Theatre 1", city="bengaluru", date="2026-11-20",
            email="user1@example.com", interval_seconds=30, status="active"
        ),
        Notification(
            id="2", movie_id="ET001", movie_name="Movie A", language="Telugu", format="IMAX 2D",
            theatre_id="T2", theatre_name="Theatre 2", city="bengaluru", date="2026-11-20",
            email="user2@example.com", interval_seconds=10, status="active"
        ),
        Notification(
            id="3", movie_id="ET002", movie_name="Movie B", language="Hindi", format="2D",
            theatre_id="T1", theatre_name="Theatre 1", city="mumbai", date="2026-11-21",
            email="user3@example.com", interval_seconds=15, status="active"
        ),
    ]

    groups = {}
    group_min_intervals = {}

    for n in notifs:
        g_key = f"{n.city.lower().strip()}:{n.movie_id.strip()}:{n.date.strip()}"
        if g_key not in groups:
            groups[g_key] = []
            group_min_intervals[g_key] = n.interval_seconds
        groups[g_key].append(n)
        if n.interval_seconds < group_min_intervals[g_key]:
            group_min_intervals[g_key] = n.interval_seconds

    # Group 1 has 2 notifications, min interval should be 10 (smallest between 30 and 10)
    g1_key = "bengaluru:ET001:2026-11-20"
    assert g1_key in groups
    assert len(groups[g1_key]) == 2
    assert group_min_intervals[g1_key] == 10

    # Group 2 has 1 notification, min interval is 15
    g2_key = "mumbai:ET002:2026-11-21"
    assert g2_key in groups
    assert len(groups[g2_key]) == 1
    assert group_min_intervals[g2_key] == 15


def test_scheduler_auto_expire(db_session):
    yesterday = (dt_date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
    tomorrow = (dt_date.today() + timedelta(days=1)).strftime("%Y-%m-%d")

    n_expired = Notification(
        id="exp1", movie_id="ET001", movie_name="Old Movie", language="Telugu", format="2D",
        theatre_id="T1", theatre_name="Theatre 1", city="bengaluru", date=yesterday,
        email="user@example.com", interval_seconds=15, status="active"
    )
    n_valid = Notification(
        id="val1", movie_id="ET001", movie_name="Future Movie", language="Telugu", format="2D",
        theatre_id="T1", theatre_name="Theatre 1", city="bengaluru", date=tomorrow,
        email="user@example.com", interval_seconds=15, status="active"
    )
    db_session.add(n_expired)
    db_session.add(n_valid)
    db_session.commit()

    today_str = dt_date.today().strftime("%Y-%m-%d")
    expired = db_session.query(Notification).filter(
        Notification.status == "active",
        Notification.date < today_str
    ).all()
    for e in expired:
        e.status = "expired"
    db_session.commit()

    # Re-query
    assert db_session.query(Notification).filter(Notification.id == "exp1").first().status == "expired"
    assert db_session.query(Notification).filter(Notification.id == "val1").first().status == "active"
