from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DBSession

from app.auth import get_identity_provider
from app.auth.base import AuthenticationError
from app.auth.cookies import (
    clear_session_cookies,
    read_session_id,
    set_session_cookie,
)
from app.auth.dependencies import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.common import ValidEmail
from app.schemas.user import UserRead
from app.services.rate_limit import RateLimitExceededError, check_rate_limit, client_ip
from app.services.session_service import (
    cleanup_user_sessions,
    create_session,
    delete_session,
)

router = APIRouter(prefix="/auth")


class LoginBody(BaseModel):
    email: ValidEmail
    password: str


@router.post("/login", response_model=UserRead)
def login(
    body: LoginBody,
    request: Request,
    response: Response,
    db: DBSession = Depends(get_db),
):
    ip = client_ip(request)
    try:
        check_rate_limit(
            f"ratelimit:login:{ip}:{body.email}",
            limit=settings.rate_limit_max_attempts,
            window_seconds=settings.rate_limit_window_seconds,
            penalty_key=f"ratelimit:penalty:{ip}",
        )
    except RateLimitExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Try again later.",
            headers={"Retry-After": str(exc.retry_after)},
        )

    provider = get_identity_provider()
    try:
        user = provider.authenticate(db, email=body.email, password=body.password)
    except AuthenticationError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Rotate: invalidate all existing sessions for this user
    cleanup_user_sessions(db, user.id)

    session = create_session(db, user.id)
    set_session_cookie(response, session.id)
    return user


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: DBSession = Depends(get_db),
):
    session_id = read_session_id(request)
    if session_id:
        delete_session(db, session_id)
    clear_session_cookies(response)
