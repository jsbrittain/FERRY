import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ExecutionEnvironment(Base):
    __tablename__ = "execution_environments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    identifier: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    runtime: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    image_reference: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    # Digest of the built runtime image, recorded after the environment image is
    # built. Part of the dependency cache key: a runtime rebuilt under the same
    # tag must invalidate cached execution images. Empty when not recorded.
    runtime_digest: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=""
    )
    definition_path: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None
    )
    validation_setup_command: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
