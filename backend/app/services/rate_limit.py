"""Redis-backed rate limiting.

A sliding window per key (for login, the client IP and email), with an
exponential penalty per client IP so repeated failures slow down without
letting one client lock a named account out from elsewhere. Falls back to a
bounded in-memory window if Redis is unavailable, so a Redis outage degrades
rate limiting rather than the login endpoint.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import defaultdict, deque

import redis
from fastapi import Request

from app.core.config import settings

logger = logging.getLogger("ferry.rate_limit")

_FALLBACK_MAX_KEYS = 10_000
_PENALTY_CAP_SECONDS = 900


class RateLimitExceededError(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = max(1, int(retry_after))
        super().__init__(f"rate limit exceeded; retry after {self.retry_after}s")


_client: redis.Redis | None = None
_fallback: dict[str, deque[float]] = defaultdict(deque)


def _redis_client() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            password=settings.redis_password,
            db=settings.redis_db,
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
    return _client


def client_ip(request: Request) -> str:
    """The client address as seen through Caddy.

    The backend is only reachable from Caddy on the internal network, so the
    forwarded header is trusted here. Direct access to the backend is not part
    of the deployment.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _fallback_check(key: str, limit: int, window_seconds: int) -> int:
    now = time.monotonic()
    if key not in _fallback and len(_fallback) >= _FALLBACK_MAX_KEYS:
        _fallback.pop(next(iter(_fallback)))
    window = _fallback[key]
    while window and now - window[0] > window_seconds:
        window.popleft()
    if len(window) >= limit:
        return max(1, int(window_seconds - (now - window[0])))
    window.append(now)
    return 0


def check_rate_limit(
    key: str,
    *,
    limit: int,
    window_seconds: int,
    penalty_key: str | None = None,
) -> None:
    """Raise :class:`RateLimitExceededError` when ``key`` exceeds ``limit``."""
    try:
        client = _redis_client()
        now = time.time()
        pipe = client.pipeline()
        pipe.zremrangebyscore(key, 0, now - window_seconds)
        pipe.zcard(key)
        pipe.zadd(key, {f"{now}:{uuid.uuid4().hex}": now})
        pipe.expire(key, window_seconds)
        _, count, _, _ = pipe.execute()
        over = count >= limit
    except redis.RedisError as exc:
        logger.warning("rate limiter unavailable; using in-memory fallback: %s", exc)
        retry_after = _fallback_check(key, limit, window_seconds)
        if retry_after:
            raise RateLimitExceededError(retry_after) from None
        return

    if not over:
        return

    retry_after = window_seconds
    if penalty_key:
        try:
            violations = client.incr(penalty_key)
            retry_after = min(
                window_seconds * (2 ** min(violations - 1, 4)),
                _PENALTY_CAP_SECONDS,
            )
            client.expire(penalty_key, retry_after)
        except redis.RedisError:
            pass
    raise RateLimitExceededError(retry_after)
