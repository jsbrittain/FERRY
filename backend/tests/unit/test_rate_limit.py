import pytest
import redis

from app.services import rate_limit
from app.services.rate_limit import RateLimitExceededError, check_rate_limit


def test_fallback_enforces_the_window(monkeypatch):
    def unavailable():
        raise redis.RedisError("redis is down")

    monkeypatch.setattr(rate_limit, "_redis_client", unavailable)
    rate_limit._fallback.clear()

    check_rate_limit("fallback-key", limit=2, window_seconds=60)
    check_rate_limit("fallback-key", limit=2, window_seconds=60)

    with pytest.raises(RateLimitExceededError):
        check_rate_limit("fallback-key", limit=2, window_seconds=60)
