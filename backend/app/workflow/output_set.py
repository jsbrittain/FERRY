import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.audit_event import SYSTEM_USER_ID
from app.models.output_set import OutputSet, OutputSetStatus
from app.services import output_service
from app.services.output_policy_service import blocked_rules, evaluate_output_set
from app.services.output_set_service import create_release_package


def _status_str(status: object) -> str:
    return status.value if hasattr(status, "value") else str(status)


def approve_output_set(db: Session, output_set: OutputSet) -> OutputSet:
    if output_set.status != OutputSetStatus.PENDING_REVIEW:
        raise ValueError(
            f"Cannot approve output set in state: {_status_str(output_set.status)}"
        )
    output_set.status = OutputSetStatus.APPROVED
    output_set.approved_at = datetime.now(timezone.utc)
    return output_set


def reject_output_set(
    db: Session,
    output_set: OutputSet,
    *,
    reason: str,
    rejected_by_id: uuid.UUID | None = None,
) -> OutputSet:
    if output_set.status != OutputSetStatus.PENDING_REVIEW:
        raise ValueError(
            f"Cannot reject output set in state: {_status_str(output_set.status)}"
        )
    if not reason or not reason.strip():
        raise ValueError("Rejection reason is required")
    output_set.status = OutputSetStatus.REJECTED
    output_set.rejection_reason = reason.strip()
    output_set.rejected_by_id = rejected_by_id
    output_set.rejected_at = datetime.now(timezone.utc)
    return output_set


def _evaluate_policy(
    db: Session, output_set: OutputSet, actor_id: uuid.UUID | None
) -> dict:
    return evaluate_output_set(
        db,
        output_set,
        root=output_service.OUTPUT_ROOT / str(output_set.execution_request_id),
        stage="release",
        actor_id=actor_id or SYSTEM_USER_ID,
    )


def release_output_set(
    db: Session,
    output_set: OutputSet,
    *,
    actor_id: uuid.UUID | None = None,
    report: dict | None = None,
) -> OutputSet:
    if output_set.status != OutputSetStatus.APPROVED:
        raise ValueError(
            f"Cannot release output set in state: {_status_str(output_set.status)}"
        )
    # Check the exact files that will enter the release package. A block
    # refuses the release; a flag is recorded for the reviewer and proceeds.
    report = report or _evaluate_policy(db, output_set, actor_id)
    if report.get("status") == "block":
        raise ValueError(
            "Release blocked by policy: " + ", ".join(blocked_rules(report))
        )
    create_release_package(output_set)
    output_set.status = OutputSetStatus.RELEASED
    output_set.released_at = datetime.now(timezone.utc)
    return output_set


def approve_and_release_output_set(
    db: Session,
    output_set: OutputSet,
    *,
    actor_id: uuid.UUID | None = None,
) -> OutputSet:
    """Approve and release as one governance action.

    The policy is evaluated before the governance state changes, so a blocked
    release leaves the set pending and still persists the report and the
    policy audit event.
    """
    report = _evaluate_policy(db, output_set, actor_id)
    if report.get("status") == "block":
        db.commit()
        raise ValueError(
            "Release blocked by policy: " + ", ".join(blocked_rules(report))
        )
    approve_output_set(db, output_set)
    return release_output_set(db, output_set, actor_id=actor_id, report=report)
