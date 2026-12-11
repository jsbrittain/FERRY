from unittest.mock import MagicMock, patch

import pytest

from app.services.data_access_service import (
    DataAccessRevokedError,
    assert_bundle_resources_allocated,
)


def _bundle(*identifiers, project_id="project"):
    bundle = MagicMock()
    bundle.project_id = project_id
    bundle.data_resources = [
        MagicMock(identifier=identifier) for identifier in identifiers
    ]
    return bundle


def test_no_resources_is_a_noop():
    db = MagicMock()
    with patch("app.services.data_access_service.validate_resources") as validate:
        assert_bundle_resources_allocated(db, _bundle())
        validate.assert_not_called()


def test_allocated_resources_pass():
    db = MagicMock()
    with patch("app.services.data_access_service.validate_resources") as validate:
        assert_bundle_resources_allocated(db, _bundle("alpha", "beta"))
        validate.assert_called_once_with(["alpha", "beta"], "project", db)


def test_revoked_resource_raises():
    db = MagicMock()
    with patch("app.services.data_access_service.validate_resources") as validate:
        validate.side_effect = ValueError(
            "Data Resources not allocated to this project: alpha"
        )
        with pytest.raises(DataAccessRevokedError, match="not allocated"):
            assert_bundle_resources_allocated(db, _bundle("alpha"))
