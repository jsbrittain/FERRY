import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.analysis_bundle import (
    AnalysisBundle,
    AnalysisBundleBuildStatus,
    AnalysisBundleStatus,
    BundleCheckStatus,
)
from app.schemas.analysis_bundle import Interpreter
from app.services.bundle_store import get_bundle_store
from app.services.data_access_service import assert_bundle_resources_allocated
from app.services.environment_builder_service import ensure_build_request
from app.services.nextflow_bundle import apply_manifest
from app.services.outputs_manifest import apply_outputs_manifest

logger = logging.getLogger("workflow.bundle")


def submit_bundle(
    db: Session,
    bundle: AnalysisBundle,
    submitted_by_id: uuid.UUID | None = None,
) -> AnalysisBundle:
    if bundle.status != AnalysisBundleStatus.DRAFT:
        raise ValueError(f"Cannot submit bundle in state: {bundle.status.value}")

    bundle_path = get_bundle_store().get_path(bundle.id)

    if bundle.interpreter == Interpreter.NEXTFLOW.value:
        # The manifest can arrive with the initial zip or with a later file
        # upload, so it is read here, when the bundle is complete. Raises
        # ManifestError (a ValueError) if it is missing or malformed.
        apply_manifest(bundle, bundle_path)

    # The expected-output declaration is reviewed with the code. A malformed
    # outputs.yml fails submission; an absent one is a policy flag later.
    apply_outputs_manifest(bundle, bundle_path)

    bundle.status = AnalysisBundleStatus.SUBMITTED
    bundle.submitted_by_id = submitted_by_id
    bundle.submitted_at = datetime.now(timezone.utc)
    # A resubmission is checked afresh, whatever the previous outcome.
    bundle.check_status = BundleCheckStatus.NOT_CHECKED
    bundle.check_log = ""
    # Build on submit so the researcher learns whether the bundle assembles
    # before a moderator spends time on it.
    ensure_build_request(db, bundle)
    return bundle


def approve_bundle(
    db: Session,
    bundle: AnalysisBundle,
    approved_disk_mb: int | None = None,
) -> AnalysisBundle:
    if bundle.status != AnalysisBundleStatus.SUBMITTED:
        raise ValueError(f"Cannot approve bundle in state: {bundle.status.value}")
    requested = getattr(bundle, "requested_disk_mb", 0)
    if not isinstance(requested, int):
        requested = 0
    quota = (
        approved_disk_mb
        if approved_disk_mb is not None
        else requested or settings.execution_disk_limit_mb
    )
    if not 1 <= quota <= settings.max_execution_disk_mb:
        raise ValueError(
            f"Disk quota must be between 1 and {settings.max_execution_disk_mb} MB"
        )
    # Approval is a decision about a built, checked artefact. Approving
    # something that has not assembled would only fail at execution.
    if bundle.build_status != AnalysisBundleBuildStatus.ENVIRONMENT_READY:
        raise ValueError(
            "The analysis environment has not finished building for this bundle."
        )
    if bundle.check_status != BundleCheckStatus.PASSED:
        raise ValueError("This bundle has not passed its checks.")
    # An allocation can be revoked between submission and review. Approving a
    # bundle that can no longer access its data would only fail at execution.
    assert_bundle_resources_allocated(db, bundle)
    bundle.status = AnalysisBundleStatus.APPROVED_FOR_EXECUTION
    bundle.approved_disk_mb = quota
    return bundle


def reject_bundle(
    db: Session,
    bundle: AnalysisBundle,
    *,
    reason: str,
    rejected_by_id: uuid.UUID | None = None,
) -> AnalysisBundle:
    if bundle.status != AnalysisBundleStatus.SUBMITTED:
        raise ValueError(f"Cannot reject bundle in state: {bundle.status.value}")
    if not reason or not reason.strip():
        raise ValueError("Rejection reason is required")
    bundle.status = AnalysisBundleStatus.REJECTED
    bundle.rejection_reason = reason.strip()
    bundle.rejected_by_id = rejected_by_id
    bundle.rejected_at = datetime.now(timezone.utc)
    return bundle


def supersede_bundle(db: Session, bundle: AnalysisBundle) -> AnalysisBundle:
    if bundle.status != AnalysisBundleStatus.APPROVED_FOR_EXECUTION:
        raise ValueError(f"Cannot supersede bundle in state: {bundle.status.value}")
    bundle.status = AnalysisBundleStatus.SUPERSEDED
    return bundle
