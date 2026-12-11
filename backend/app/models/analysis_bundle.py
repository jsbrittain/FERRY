import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.db.base import Base
from app.db.enum_utils import enum_values

if TYPE_CHECKING:
    from app.models.ai_bundle_review import AIBundleReview
    from app.models.data_resource import DataResource
    from app.models.execution_environment import ExecutionEnvironment
    from app.models.execution_image import ExecutionImage
    from app.models.project import Project
    from app.models.user import User


class AnalysisBundleStatus(str, enum.Enum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED_FOR_EXECUTION = "approved_for_execution"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class AnalysisBundleBuildStatus(str, enum.Enum):
    ENVIRONMENT_NOT_BUILT = "environment_not_built"
    ENVIRONMENT_BUILDING = "environment_building"
    ENVIRONMENT_READY = "environment_ready"
    ENVIRONMENT_BUILD_FAILED = "environment_build_failed"


class BundleCheckStatus(str, enum.Enum):
    """Result of the static check run after a successful build."""

    NOT_CHECKED = "not_checked"
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"


class BuildStrategy(str, enum.Enum):
    INSTITUTIONAL = "institutional"
    CUSTOM = "custom"


class AnalysisBundle(Base):
    __tablename__ = "analysis_bundles"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    created_by_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    execution_environment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("execution_environments.id"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[AnalysisBundleStatus] = mapped_column(
        Enum(
            AnalysisBundleStatus,
            name="analysis_bundle_status",
            values_callable=enum_values,
        ),
        nullable=False,
        default=AnalysisBundleStatus.DRAFT,
    )
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    entrypoint: Mapped[str] = mapped_column(String(255), nullable=False)
    interpreter: Mapped[str] = mapped_column(
        String(20), nullable=False, default="python"
    )
    arguments: Mapped[str] = mapped_column(Text, nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    outputs: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # True when the bundle carries an outputs.yml declaration (or the API
    # supplied a non-empty output list). Distinguishes "declared no outputs"
    # from "did not declare outputs", which the release policy treats differently.
    outputs_declared: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    parameters: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Declared container images (Nextflow execution class), parsed from the
    # bundle's ferry.yml at upload so a reviewer can see exactly what will run
    # before approving. Empty for other interpreters.
    images: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'::json")
    )
    # Per-image platform pins declared in ferry.yml. Empty for bundles that do
    # not pin any image, and for non-Nextflow bundles. Reviewer-visible state:
    # it is part of the approved artefact.
    image_platforms: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'::json")
    )
    # Requested runtime scratch quota. Zero means the platform default.
    requested_disk_mb: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Set at approval; the value copied onto each execution request.
    approved_disk_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_repo: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    source_commit: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default=""
    )
    build_strategy: Mapped[BuildStrategy] = mapped_column(
        Enum(BuildStrategy, name="build_strategy", values_callable=enum_values),
        nullable=False,
        default=BuildStrategy.INSTITUTIONAL,
        server_default=BuildStrategy.INSTITUTIONAL.value,
    )
    # NOTE:
    # This field mirrors the BuildRequest lifecycle for historical reasons.
    # Environment preparation is owned by BuildRequest, not AnalysisBundle.
    # This field is retained for backwards compatibility and is expected
    # to be removed in a future governance refactor.
    build_status: Mapped[AnalysisBundleBuildStatus] = mapped_column(
        Enum(
            AnalysisBundleBuildStatus,
            name="analysis_bundle_build_status",
            values_callable=enum_values,
        ),
        nullable=False,
        default=AnalysisBundleBuildStatus.ENVIRONMENT_NOT_BUILT,
    )
    build_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Static check outcome. The full output is in the BuildRequest log; this is
    # what the review queue reads.
    check_status: Mapped[BundleCheckStatus] = mapped_column(
        Enum(
            BundleCheckStatus,
            name="bundle_check_status",
            values_callable=enum_values,
        ),
        nullable=False,
        default=BundleCheckStatus.NOT_CHECKED,
        server_default=BundleCheckStatus.NOT_CHECKED.value,
    )
    check_log: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    execution_image_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("execution_images.id"), nullable=True
    )
    submitted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejected_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    rejected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    project: Mapped["Project"] = relationship(backref="analysis_bundles")
    created_by: Mapped["User"] = relationship(
        foreign_keys=[created_by_id],
        backref="created_bundles",
    )
    submitted_by: Mapped["User | None"] = relationship(foreign_keys=[submitted_by_id])
    rejected_by: Mapped["User | None"] = relationship(foreign_keys=[rejected_by_id])
    execution_environment: Mapped["ExecutionEnvironment | None"] = relationship()
    execution_image: Mapped["ExecutionImage | None"] = relationship()

    data_resources: Mapped[list["DataResource"]] = relationship(
        secondary="analysis_bundle_data_resources",
    )

    ai_review: Mapped["AIBundleReview | None"] = relationship(
        back_populates="bundle", uselist=False
    )


class AnalysisBundleDataResource(Base):
    __tablename__ = "analysis_bundle_data_resources"

    analysis_bundle_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_bundles.id"), primary_key=True
    )
    data_resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_resources.id"), primary_key=True
    )
