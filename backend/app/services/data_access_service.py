"""Execution-time checks that a bundle's declared resources are still allocated.

Bundle creation and submission validate that every declared resource is
allocated to the project. An allocation can be revoked afterwards — for
example when a data owner withdraws access — and an approved bundle would
otherwise keep mounting it. Execution re-checks, and fails closed.
"""

from sqlalchemy.orm import Session

from app.models.analysis_bundle import AnalysisBundle
from app.services.analysis_bundle_service import validate_resources


class DataAccessRevokedError(ValueError):
    """Raised when a bundle references a resource no longer allocated."""


def assert_bundle_resources_allocated(db: Session, bundle: AnalysisBundle) -> None:
    """Raise :class:`DataAccessRevoked` if any declared resource is not allocated.

    A bundle with no declared resources is valid: some analyses only produce
    output from their own inputs.
    """
    identifiers = [resource.identifier for resource in bundle.data_resources]
    if not identifiers:
        return
    try:
        validate_resources(identifiers, bundle.project_id, db)
    except ValueError as exc:
        raise DataAccessRevokedError(str(exc)) from exc
