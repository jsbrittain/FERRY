import uuid
from typing import Dict, List, Sequence

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.analysis_bundle import AnalysisBundle, AnalysisBundleStatus
from app.models.audit_event import AuditEventType
from app.models.execution_request import ExecutionRequest, ExecutionRequestStatus
from app.models.output_set import OutputSet, OutputSetStatus
from app.models.project import Project
from app.models.project_membership import ProjectMembership
from app.models.user import User
from app.schemas.project import ProjectCreate
from app.services.audit_service import create_audit_event


def list_projects(db: Session, user_id: uuid.UUID) -> List[Project]:
    membership_ids = (
        db.query(ProjectMembership.project_id)
        .filter(ProjectMembership.user_id == user_id)
        .subquery()
    )
    return (
        db.query(Project)
        .filter(Project.id.in_(membership_ids))
        .order_by(Project.name)
        .all()
    )


def project_counts(
    db: Session, project_ids: Sequence[uuid.UUID]
) -> Dict[uuid.UUID, Dict[str, int]]:
    """Count the work queued in each project, in three grouped queries.

    The Projects list needs these counts for every project the user belongs to.
    Fetching them per project costs three requests per project, which grows
    without bound as a user accumulates projects and saturates the connection
    pool. Aggregating here keeps the list page's cost independent of project
    count.
    """
    counts: Dict[uuid.UUID, Dict[str, int]] = {
        project_id: {
            "draft": 0,
            "awaiting_approval": 0,
            "ready": 0,
            "running": 0,
            "awaiting_release": 0,
            "released": 0,
        }
        for project_id in project_ids
    }
    if not project_ids:
        return counts

    bundle_keys = {
        AnalysisBundleStatus.DRAFT: "draft",
        AnalysisBundleStatus.SUBMITTED: "awaiting_approval",
        AnalysisBundleStatus.APPROVED_FOR_EXECUTION: "ready",
    }
    for project_id, status, total in (
        db.query(AnalysisBundle.project_id, AnalysisBundle.status, func.count())
        .filter(AnalysisBundle.project_id.in_(project_ids))
        .group_by(AnalysisBundle.project_id, AnalysisBundle.status)
    ):
        key = bundle_keys.get(status)
        if key is not None:
            counts[project_id][key] += total

    for project_id, total in (
        db.query(ExecutionRequest.project_id, func.count())
        .filter(
            ExecutionRequest.project_id.in_(project_ids),
            ExecutionRequest.status.in_(
                [ExecutionRequestStatus.PENDING, ExecutionRequestStatus.RUNNING]
            ),
        )
        .group_by(ExecutionRequest.project_id)
    ):
        counts[project_id]["running"] += total

    for project_id, status, total in (
        db.query(ExecutionRequest.project_id, OutputSet.status, func.count())
        .join(OutputSet, OutputSet.execution_request_id == ExecutionRequest.id)
        .filter(ExecutionRequest.project_id.in_(project_ids))
        .group_by(ExecutionRequest.project_id, OutputSet.status)
    ):
        if status in (OutputSetStatus.PENDING_REVIEW, OutputSetStatus.APPROVED):
            counts[project_id]["awaiting_release"] += total
        elif status is OutputSetStatus.RELEASED:
            counts[project_id]["released"] += total

    return counts


def create_project(db: Session, data: ProjectCreate, owner_id: uuid.UUID) -> Project:
    project = Project(
        name=data.name,
        description=data.description,
        owner_id=owner_id,
    )
    db.add(project)
    db.flush()

    membership = ProjectMembership(
        project_id=project.id,
        user_id=owner_id,
        created_by_id=owner_id,
    )
    db.add(membership)
    create_audit_event(
        db,
        event_type=AuditEventType.PROJECT_CREATED,
        actor_id=owner_id,
        project_id=project.id,
        resource_type="project",
        resource_id=project.id,
        metadata={"project_name": project.name},
    )
    db.commit()
    db.refresh(project)
    return project


def add_member(
    db: Session, project_id: uuid.UUID, user: User, invited_by_id: uuid.UUID
) -> ProjectMembership:
    existing = (
        db.query(ProjectMembership)
        .filter(
            ProjectMembership.project_id == project_id,
            ProjectMembership.user_id == user.id,
        )
        .first()
    )
    if existing is not None:
        return existing

    membership = ProjectMembership(
        project_id=project_id,
        user_id=user.id,
        created_by_id=invited_by_id,
    )
    db.add(membership)
    create_audit_event(
        db,
        event_type=AuditEventType.PROJECT_MEMBER_ADDED,
        actor_id=invited_by_id,
        project_id=project_id,
        resource_type="project",
        resource_id=project_id,
        metadata={
            "member_email": user.email,
            "member_display_name": user.display_name,
        },
    )
    db.commit()
    db.refresh(membership)
    return membership


def remove_member(
    db: Session, project_id: uuid.UUID, user_id: uuid.UUID, actor_id: uuid.UUID
) -> bool:
    member_user = db.query(User).filter(User.id == user_id).first()
    result = (
        db.query(ProjectMembership)
        .filter(
            ProjectMembership.project_id == project_id,
            ProjectMembership.user_id == user_id,
        )
        .delete()
    )
    if result > 0 and member_user is not None:
        create_audit_event(
            db,
            event_type=AuditEventType.PROJECT_MEMBER_REMOVED,
            actor_id=actor_id,
            project_id=project_id,
            resource_type="project",
            resource_id=project_id,
            metadata={
                "member_user_id": str(user_id),
                "member_email": member_user.email,
            },
        )
    db.commit()
    return result > 0


def list_members(db: Session, project_id: uuid.UUID) -> List[dict]:
    rows = (
        db.query(ProjectMembership, User)
        .join(User, ProjectMembership.user_id == User.id)
        .filter(ProjectMembership.project_id == project_id)
        .order_by(User.display_name)
        .all()
    )
    return [
        {
            "user_id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "added_at": membership.created_at,
        }
        for membership, user in rows
    ]
