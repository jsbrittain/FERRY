import logging
import time

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

logger = logging.getLogger("ferry.db")

# A connection held this long is worth naming: it is either a slow query or a
# request that kept its session while doing something other than talking to the
# database, and either way it is what starves the pool.
SLOW_HOLD_SECONDS = 10.0

# Sized for the ASGI threadpool, not the SQLAlchemy defaults: a single page load
# can issue enough parallel requests to exhaust a 5 + 10 overflow pool.
# pool_pre_ping avoids handing out connections broken by a Postgres restart.
# The pool timeout is deliberately short: when the pool is exhausted, failing in
# seconds is more useful than stalling for half a minute, and it makes the
# exhaustion visible instead of hiding a design fault behind a long wait.
engine = create_engine(
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout,
    pool_pre_ping=True,
    pool_recycle=1800,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@event.listens_for(engine, "checkout")
def _record_checkout(dbapi_connection, connection_record, connection_proxy):
    connection_record.info["checked_out_at"] = time.monotonic()


@event.listens_for(engine, "checkin")
def _log_slow_hold(dbapi_connection, connection_record):
    started = connection_record.info.pop("checked_out_at", None)
    if started is None:
        return
    held_for = time.monotonic() - started
    if held_for >= SLOW_HOLD_SECONDS:
        logger.warning(
            "Database connection held for %.1fs; pool: %s",
            held_for,
            engine.pool.status(),
        )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
