from sqlalchemy.pool import QueuePool

from app.core.config import settings
from app.db.session import engine


def test_pool_is_sized_for_server_concurrency():
    """The pool must exceed the concurrency one page load can generate.

    The SQLAlchemy defaults (5 + 10 overflow) are smaller than the ASGI
    threadpool, which caused requests to wait the full pool timeout.
    """
    pool = engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.size() == settings.db_pool_size
    assert settings.db_pool_size + settings.db_max_overflow >= 20


def test_pool_checks_connections_before_use():
    assert engine.pool._pre_ping is True
