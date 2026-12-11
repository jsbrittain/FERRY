import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.build_request import BuildRequest


class ExecutionImage(Base):
    __tablename__ = "execution_images"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    execution_environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    dependency_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    image_reference: Mapped[str] = mapped_column(String(255), nullable=False)
    # Content digest of the built image. Locally built images have no
    # RepoDigest, so this is the image ID (sha256:...), which is content
    # addressed. Empty for images built before digests were recorded.
    image_digest: Mapped[str] = mapped_column(
        String(71), nullable=False, default="", server_default=""
    )
    # The resolved dependency set captured after the build. Structured so a
    # reviewer can diff it and the release package can carry it.
    resolved_dependencies: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'::json")
    )
    builder_type: Mapped[str] = mapped_column(String(50), nullable=False)
    build_log: Mapped[str] = mapped_column(Text, nullable=False, default="")
    size_bytes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Resolved platform per declared task image, and the registry digests that
    # were resolved at build time. These are provenance, not configuration.
    platforms: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'::json")
    )
    image_digests: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'::json")
    )
    # Foreign-architecture platforms present in this execution image. Recorded
    # so execution can enable the Sysbox binfmt helper and audit the fact.
    emulated_platforms: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'::json")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    build_requests: Mapped[list["BuildRequest"]] = relationship(
        back_populates="execution_image"
    )

    __table_args__ = (
        UniqueConstraint(
            "execution_environment_id",
            "dependency_hash",
            name="uq_execution_image_env_hash",
        ),
    )
