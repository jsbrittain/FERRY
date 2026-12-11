import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.db.base import Base
from app.db.enum_utils import enum_values

if TYPE_CHECKING:
    from app.models.analysis_bundle import AnalysisBundle
    from app.models.execution_environment import ExecutionEnvironment
    from app.models.execution_image import ExecutionImage


class BuildRequestStatus(str, enum.Enum):
    PENDING = "pending"
    BUILDING = "building"
    COMPLETED = "completed"
    FAILED = "failed"


class BuildRequest(Base):
    __tablename__ = "build_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    execution_environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("execution_environments.id"), nullable=False
    )
    analysis_bundle_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_bundles.id"), nullable=False
    )
    dependency_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    builder_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # The sandbox policy the build ran under. Provenance, not configuration:
    # it records the daemon, network, and limits in force at build time.
    build_policy: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'::json")
    )
    timeout_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3600, server_default="3600"
    )
    status: Mapped[BuildRequestStatus] = mapped_column(
        Enum(
            BuildRequestStatus,
            name="build_request_status",
            values_callable=enum_values,
        ),
        nullable=False,
        default=BuildRequestStatus.PENDING,
    )
    # How many times this build has been started. An interrupted build is
    # requeued once; a second interruption fails it rather than looping.
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    execution_image_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("execution_images.id"), nullable=True
    )
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    log: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    execution_environment: Mapped["ExecutionEnvironment"] = relationship()
    analysis_bundle: Mapped["AnalysisBundle"] = relationship()
    execution_image: Mapped["ExecutionImage | None"] = relationship(
        back_populates="build_requests"
    )
