from datetime import datetime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session as DBSession

from app.core.config import settings
from app.models.session import Session

# Updating last_seen_at on every request would write on every API call. A
# minute of resolution is enough for an idle timeout measured in hours.
LAST_SEEN_UPDATE_SECONDS = 60


def create_session(db: DBSession, user_id: str) -> Session:
    session = Session(
        user_id=user_id,
        expires_at=Session.default_expiry(),
        last_seen_at=datetime.now(timezone.utc),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def cleanup_user_sessions(db: DBSession, user_id: str) -> int:
    count = (
        db.query(Session)
        .filter(Session.user_id == user_id)
        .delete(synchronize_session="fetch")
    )
    db.commit()
    return count


def get_valid_session(db: DBSession, session_id: str) -> Session | None:
    session = db.query(Session).filter(Session.id == session_id).first()
    if session is None:
        return None

    now = datetime.now(timezone.utc)
    created = session.created_at or now
    last_seen = session.last_seen_at or created
    absolute_deadline = created + timedelta(seconds=settings.max_session_ttl_seconds)
    idle_deadline = last_seen + timedelta(seconds=settings.session_idle_seconds)

    if session.expires_at < now or now >= idle_deadline or now >= absolute_deadline:
        db.delete(session)
        db.commit()
        return None

    # Slide the session TTL, bounded by the absolute lifetime. Throttled so a
    # busy session does not write on every request.
    if (
        session.last_seen_at is None
        or (now - session.last_seen_at).total_seconds() >= LAST_SEEN_UPDATE_SECONDS
    ):
        session.last_seen_at = now
        session.expires_at = min(
            now + timedelta(seconds=settings.session_ttl_seconds),
            absolute_deadline,
        )
        db.commit()

    return session


def delete_session(db: DBSession, session_id: str) -> None:
    session = db.query(Session).filter(Session.id == session_id).first()
    if session is not None:
        db.delete(session)
        db.commit()


def cleanup_expired_sessions(db: DBSession) -> int:
    now = datetime.now(timezone.utc)
    idle_cutoff = now - timedelta(seconds=settings.session_idle_seconds)
    count = (
        db.query(Session)
        .filter(
            or_(
                Session.expires_at < now,
                Session.last_seen_at.is_(None),
                Session.last_seen_at < idle_cutoff,
            )
        )
        .delete(synchronize_session="fetch")
    )
    db.commit()
    return count
