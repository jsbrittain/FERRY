from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

# Sized for the ASGI threadpool, not the SQLAlchemy defaults: a single page load
# issues enough parallel requests to exhaust a 5 + 10 overflow pool, after which
# every request waits the full pool timeout. pool_pre_ping avoids handing out
# connections broken by a Postgres restart.
engine = create_engine(
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout,
    pool_pre_ping=True,
    pool_recycle=1800,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
