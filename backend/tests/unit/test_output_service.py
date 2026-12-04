import json
import uuid
import zipfile
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.models.execution_request import ExecutionRequestStatus
from app.services.output_service import get_output, transition_request_status
from app.services.output_set_service import build_output_zip


class TestGetOutput:
    def test_found(self):
        db = MagicMock()
        expected = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = expected
        result = get_output(db, uuid.uuid4())
        assert result == expected

    def test_not_found(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        result = get_output(db, uuid.uuid4())
        assert result is None


class TestTransitionRequestStatus:
    def test_transition(self):
        db = MagicMock()
        request = MagicMock()
        request.id = uuid.uuid4()
        db.query.return_value.filter.return_value.first.return_value = request

        result = transition_request_status(
            db, request.id, ExecutionRequestStatus.RUNNING
        )

        assert request.status == ExecutionRequestStatus.RUNNING
        assert result == request
        db.commit.assert_called_once()

    def test_not_found(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        with pytest.raises(ValueError, match="Execution request not found"):
            transition_request_status(db, uuid.uuid4(), ExecutionRequestStatus.RUNNING)


def test_output_metadata_records_image_platform_provenance(tmp_path, monkeypatch):
    from app.services import output_set_service

    request_id = uuid.uuid4()
    output_root = tmp_path / "outputs"
    output_dir = output_root / str(request_id)
    output_dir.mkdir(parents=True)
    (output_dir / "arch.txt").write_text("x86_64\n")
    monkeypatch.setattr(output_set_service, "OUTPUT_ROOT", output_root)

    execution_image = SimpleNamespace(
        platforms={"repo/tool:1": "linux/amd64"},
        image_digests={"repo/tool:1": "sha256:" + "f" * 64},
        emulated_platforms=["linux/amd64"],
    )
    request = SimpleNamespace(
        id=request_id,
        name="Architecture test",
        analysis_bundle=SimpleNamespace(execution_image=execution_image),
    )
    output_set = SimpleNamespace(
        execution_request=request,
        outputs=[SimpleNamespace(filename="arch.txt", size=7)],
    )
    zip_path = tmp_path / "release.zip"

    build_output_zip(output_set, zip_path)

    with zipfile.ZipFile(zip_path) as zf:
        metadata = json.loads(zf.read("execution_metadata.json"))
    assert metadata["image_platforms"] == {"repo/tool:1": "linux/amd64"}
    assert metadata["emulated_platforms"] == ["linux/amd64"]
    assert metadata["image_digests"]["repo/tool:1"].startswith("sha256:")
