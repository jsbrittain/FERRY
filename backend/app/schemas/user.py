import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.user import UserRole
from app.schemas.common import ValidEmail

PASSWORD_MIN_LENGTH = 12
_WEAK_PASSWORDS = {"admin", "password", "changeme", "ferry", "password1234"}


def _validate_password(value: str | None) -> str | None:
    if value is None:
        return None
    if value.strip().lower() in _WEAK_PASSWORDS:
        raise ValueError("Choose a stronger password")
    return value


class UserRead(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: UserRole
    roles: list[UserRole]
    capabilities: list[str] = Field(validation_alias="capability_names")
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True, "populate_by_name": True}


class UserCreate(BaseModel):
    email: ValidEmail
    display_name: str
    password: str = Field(min_length=PASSWORD_MIN_LENGTH)
    roles: list[UserRole] = [UserRole.RESEARCHER]

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return _validate_password(v)


class UserUpdate(BaseModel):
    display_name: str | None = None
    password: str | None = Field(default=None, min_length=PASSWORD_MIN_LENGTH)
    roles: list[UserRole] | None = None
    advanced_capabilities: list[str] | None = None

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str | None) -> str | None:
        return _validate_password(v)
