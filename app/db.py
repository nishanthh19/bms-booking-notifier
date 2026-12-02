from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from app.config import settings

engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False} if "sqlite" in settings.DATABASE_URL else {},
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    from app import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    try:
        inspector = inspect(engine)
        if "notifications" in inspector.get_table_names():
            cols = [c["name"] for c in inspector.get_columns("notifications")]
            if "is_checking" not in cols:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE notifications ADD COLUMN is_checking BOOLEAN DEFAULT FALSE"))
                    conn.commit()
    except Exception:
        pass
