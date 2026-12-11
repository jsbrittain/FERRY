import enum
import uuid
from datetime import datetime

from pydantic import BaseModel, Field, computed_field, field_validator

from app.models.analysis_bundle import AnalysisBundleBuildStatus, AnalysisBundleStatus
from app.schemas.ai_bundle_review import AIBundleReviewRead
from app.schemas.execution_environment import _display_name


class Interpreter(str, enum.Enum):
    PYTHON = "python"
    SHELL = "shell"
    R = "r"
    NEXTFLOW = "nextflow"

    @property
    def executable(self) -> str:
        return {
            "python": "python",
            "shell": "bash",
            "r": "Rscript",
            "nextflow": "nextflow",
        }[self.value]

    @property
    def label(self) -> str:
        return {
            "python": "Python",
            "shell": "Shell",
            "r": "R",
            "nextflow": "Nextflow",
        }[self.value]


class AnalysisBundleCreate(BaseModel):
    # NOTE: lifecycle state is owned by the server, not supplied by clients.
    #       Draft bundles may be created with only a name; missing fields
    #       are populated with sensible defaults. Full validation occurs
    #       at submission time.
    name: str
    execution_environment_id: uuid.UUID | None = None
    version: str = ""
    entrypoint: str = ""
    interpreter: Interpreter = Interpreter.PYTHON
    arguments: str = ""
    description: str = ""
    resource_identifiers: list[str] = []
    outputs: list[str] = []
    parameters: dict = {}
    build_strategy: str = "institutional"
    requested_disk_mb: int = Field(default=0, ge=0)


class ApproveBundleRequest(BaseModel):
    approved_disk_mb: int | None = Field(default=None, ge=1)


class RejectBundleRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def strip_whitespace(cls, v: str) -> str:
        return v.strip()


class AnalysisBundleRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    created_by_id: uuid.UUID
    submitted_by_id: uuid.UUID | None = None
    rejection_reason: str | None = None
    execution_environment_id: uuid.UUID | None = None
    name: str
    source_path: str
    status: AnalysisBundleStatus
    runtime: str
    version: str
    entrypoint: str
    interpreter: str = "python"
    arguments: str = ""
    description: str
    build_strategy: str = "institutional"
    build_status: AnalysisBundleBuildStatus = (
        AnalysisBundleBuildStatus.ENVIRONMENT_NOT_BUILT
    )
    build_error: str = ""
    build_log: str = ""
    check_status: str = "not_checked"
    check_log: str = ""
    resource_identifiers: list[str] = []
    outputs: list[str] = []
    outputs_declared: bool = False
    parameters: dict = {}
    images: list[str] = []
    image_platforms: dict[str, str] = {}
    image_digest: str = ""
    resolved_dependencies: dict = {}
    source_repo: str = ""
    source_commit: str = ""
    requested_disk_mb: int = 0
    approved_disk_mb: int | None = None
    created_at: datetime
    updated_at: datetime
    project_name: str = ""
    ai_review: AIBundleReviewRead | None = None

    @computed_field
    @property
    def display_runtime(self) -> str:
        return _display_name(self.runtime) if self.runtime else "Not configured"

    model_config = {"from_attributes": True}


class AnalysisBundleUpdate(BaseModel):
    name: str | None = None
    execution_environment_id: uuid.UUID | None = None
    version: str | None = None
    entrypoint: str | None = None
    interpreter: Interpreter | None = None
    arguments: str | None = None
    description: str | None = None
    resource_identifiers: list[str] | None = None
    outputs: list[str] | None = None
    parameters: dict | None = None
    build_strategy: str | None = None
    requested_disk_mb: int | None = Field(default=None, ge=0)
