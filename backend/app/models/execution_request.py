import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.db.base import Base
from app.db.enum_utils import enum_values

if TYPE_CHECKING:
    from app.models.analysis_bundle import AnalysisBundle
    from app.models.output_set import OutputSet
    from app.models.project import Project
    from app.models.user import User


class ExecutionRequestStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"


class ExecutionRequest(Base):
    __tablename__ = "execution_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    analysis_bundle_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_bundles.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3600, server_default="3600"
    )
    # Snapshot of the bundle's approved quota at request creation.
    disk_limit_mb: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    parameter_overrides: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict
    )
    status: Mapped[ExecutionRequestStatus] = mapped_column(
        Enum(
            ExecutionRequestStatus,
            name="execution_request_status",
            values_callable=enum_values,
        ),
        nullable=False,
        default=ExecutionRequestStatus.PENDING,
    )
    # How many times this execution has been started. An interrupted execution
    # is requeued once; a second interruption fails it rather than looping.
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    log: Mapped[str] = mapped_column(Text, nullable=False, default="")
    requested_by_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    cancelled_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    project: Mapped["Project"] = relationship()
    analysis_bundle: Mapped["AnalysisBundle"] = relationship()
    requested_by: Mapped["User"] = relationship(foreign_keys=[requested_by_id])
    cancelled_by: Mapped[Optional["User"]] = relationship(
        foreign_keys=[cancelled_by_id]
    )
    output_set: Mapped[Optional["OutputSet"]] = relationship(
        back_populates="execution_request", uselist=False
    )
