"""
Authoritative ORM model registration point.

Every application entry point (backend, worker, Alembic) MUST import
this module before using the ORM, ensuring all models are registered
with ``Base`` and mapper configuration is deterministic.

If you add a new model module under ``app.models``, import it here.
"""

from app.db.base import Base
from app.models.ai_bundle_review import AIBundleReview, AIBundleReviewStatus
from app.models.ai_output_set_review import AIOutputSetReview, AIOutputSetReviewStatus
from app.models.analysis_bundle import (
    AnalysisBundle,
    AnalysisBundleBuildStatus,
    AnalysisBundleDataResource,
    AnalysisBundleStatus,
)
from app.models.audit_event import (
    SYSTEM_USER_ID,
    WORKER_USER_ID,
    AuditEvent,
    AuditEventType,
)
from app.models.build_request import BuildRequest, BuildRequestStatus
from app.models.capability import Capability, CapabilityRecord, UserCapability
from app.models.data_resource import DataResource
from app.models.execution_environment import ExecutionEnvironment
from app.models.execution_image import ExecutionImage
from app.models.execution_request import ExecutionRequest, ExecutionRequestStatus
from app.models.output import Output
from app.models.output_set import OutputSet, OutputSetStatus
from app.models.platform_setting import PlatformSetting, SettingKey
from app.models.project import Project
from app.models.project_data_resource import ProjectResourceAllocation
from app.models.project_membership import ProjectMembership
from app.models.role import RoleRecord
from app.models.role_capability import RoleCapability
from app.models.session import Session
from app.models.terms_acceptance import TermsAcceptance
from app.models.terms_of_service import TermsOfService
from app.models.user import User, UserRole
from app.models.user_role import UserRoleAssignment

__all__ = [
    "AIBundleReview",
    "AIBundleReviewStatus",
    "AIOutputSetReview",
    "AIOutputSetReviewStatus",
    "AuditEvent",
    "AuditEventType",
    "SYSTEM_USER_ID",
    "WORKER_USER_ID",
    "AnalysisBundle",
    "AnalysisBundleBuildStatus",
    "AnalysisBundleDataResource",
    "AnalysisBundleStatus",
    "Base",
    "BuildRequest",
    "BuildRequestStatus",
    "Capability",
    "CapabilityRecord",
    "DataResource",
    "ExecutionEnvironment",
    "ExecutionImage",
    "ExecutionRequest",
    "ExecutionRequestStatus",
    "Output",
    "OutputSet",
    "OutputSetStatus",
    "Project",
    "PlatformSetting",
    "ProjectMembership",
    "ProjectResourceAllocation",
    "RoleCapability",
    "RoleRecord",
    "SettingKey",
    "Session",
    "TermsAcceptance",
    "TermsOfService",
    "User",
    "UserCapability",
    "UserRole",
    "UserRoleAssignment",
]
