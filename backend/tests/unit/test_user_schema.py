import pytest
from pydantic import ValidationError

from app.schemas.user import UserCreate, UserUpdate


def test_password_must_be_at_least_twelve_characters():
    with pytest.raises(ValidationError):
        UserCreate(email="a@b.co", display_name="A", password="eleven-char")
    UserCreate(email="a@b.co", display_name="A", password="twelve-chars!")


def test_known_default_password_is_rejected():
    with pytest.raises(ValidationError):
        UserCreate(email="a@b.co", display_name="A", password="password1234")


def test_update_password_follows_the_same_policy():
    with pytest.raises(ValidationError):
        UserUpdate(password="short")
    UserUpdate(password="twelve-chars!")
