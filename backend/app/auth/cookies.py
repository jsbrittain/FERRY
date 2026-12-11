"""Session cookie names and helpers.

``__Host-`` is the correct name for a secure cookie: the prefix forces the
browser to require HTTPS, a ``/`` path and no ``Domain`` attribute, which is
exactly the shape FERRY uses. Development over plain HTTP cannot use it, so the
insecure installation keeps the original ``session_id`` name. Reads accept
either name so a deployment can move between them without logging everyone out.
"""

from fastapi import Request, Response

from app.core.config import settings

SECURE_COOKIE_NAME = "__Host-ferry_session"
INSECURE_COOKIE_NAME = "session_id"
COOKIE_NAMES = (SECURE_COOKIE_NAME, INSECURE_COOKIE_NAME)


def active_cookie_name() -> str:
    return SECURE_COOKIE_NAME if settings.cookie_secure else INSECURE_COOKIE_NAME


def read_session_id(request: Request) -> str | None:
    for name in COOKIE_NAMES:
        value = request.cookies.get(name)
        if value:
            return value
    return None


def set_session_cookie(response: Response, session_id: str) -> None:
    name = active_cookie_name()
    response.set_cookie(
        key=name,
        value=session_id,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    # Clear the other name so a transition does not leave a second live cookie.
    other = INSECURE_COOKIE_NAME if name == SECURE_COOKIE_NAME else SECURE_COOKIE_NAME
    response.delete_cookie(key=other, path="/")


def clear_session_cookies(response: Response) -> None:
    for name in COOKIE_NAMES:
        response.delete_cookie(key=name, path="/")
