from app.auth import cookies
from app.core.config import settings


def test_cookie_name_follows_secure_setting(monkeypatch):
    monkeypatch.setattr(settings, "secure_cookie", True)
    assert cookies.active_cookie_name() == cookies.SECURE_COOKIE_NAME

    monkeypatch.setattr(settings, "secure_cookie", False)
    assert cookies.active_cookie_name() == cookies.INSECURE_COOKIE_NAME


def test_cookie_secure_derives_from_public_url(monkeypatch):
    monkeypatch.setattr(settings, "secure_cookie", None)
    monkeypatch.setattr(settings, "public_url", "https://ferry.example.org")
    assert settings.cookie_secure is True

    monkeypatch.setattr(settings, "public_url", "http://localhost:8000")
    assert settings.cookie_secure is False

    monkeypatch.setattr(settings, "secure_cookie", False)
    assert settings.cookie_secure is False
