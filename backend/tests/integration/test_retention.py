import os
from datetime import datetime, timedelta, timezone

import pytest

from app.models.analysis_bundle import AnalysisBundle, AnalysisBundleStatus
from app.models.build_request import BuildRequest, BuildRequestStatus
from app.models.execution_environment import ExecutionEnvironment
from app.models.execution_image import ExecutionImage
from app.models.execution_request import ExecutionRequest, ExecutionRequestStatus
from app.models.output_set import OutputSet, OutputSetStatus
from app.models.project import Project
from app.services import retention_service


@pytest.fixture
def project(db_session, admin_user):
    project = Project(name="Retention Project", owner_id=admin_user.id)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)
    return project


@pytest.fixture
def environment(db_session):
    environment = ExecutionEnvironment(
        identifier="retention-env",
        name="Retention Environment",
        runtime="python-3.13",
        description="Test environment",
        status="active",
        image_reference="ferry/python-3.13:3.13.18",
    )
    db_session.add(environment)
    db_session.commit()
    db_session.refresh(environment)
    return environment


def _image(db_session, environment, reference, hash_suffix):
    image = ExecutionImage(
        execution_environment_id=environment.id,
        dependency_hash=hash_suffix * 64,
        image_reference=reference,
        builder_type="python",
    )
    db_session.add(image)
    db_session.flush()
    return image


def _bundle(db_session, project, admin_user, environment, status, image=None):
    bundle = AnalysisBundle(
        project_id=project.id,
        created_by_id=admin_user.id,
        execution_environment_id=environment.id,
        name=f"Bundle {status}",
        version="1.0.0",
        entrypoint="run.py",
        status=status,
        execution_image_id=image.id if image else None,
    )
    db_session.add(bundle)
    db_session.flush()
    return bundle


def test_select_images_keeps_only_live_references(
    db_session, project, admin_user, environment
):
    live = _image(db_session, environment, "ferry/test:live", "a")
    draft = _image(db_session, environment, "ferry/test:draft", "b")
    rejected = _image(db_session, environment, "ferry/test:rejected", "c")
    build_live = _image(db_session, environment, "ferry/test:build-live", "d")
    orphan = _image(db_session, environment, "ferry/test:orphan", "e")

    _bundle(
        db_session,
        project,
        admin_user,
        environment,
        AnalysisBundleStatus.APPROVED_FOR_EXECUTION,
        live,
    )
    _bundle(
        db_session, project, admin_user, environment, AnalysisBundleStatus.DRAFT, draft
    )
    _bundle(
        db_session,
        project,
        admin_user,
        environment,
        AnalysisBundleStatus.REJECTED,
        rejected,
    )
    build_bundle = _bundle(
        db_session, project, admin_user, environment, AnalysisBundleStatus.DRAFT
    )
    db_session.add(
        BuildRequest(
            execution_environment_id=environment.id,
            analysis_bundle_id=build_bundle.id,
            dependency_hash="d" * 64,
            builder_type="python",
            status=BuildRequestStatus.PENDING,
            execution_image_id=build_live.id,
        )
    )
    db_session.commit()

    selected = {image.id for image in retention_service.select_images(db_session)}

    assert selected == {draft.id, rejected.id, orphan.id}
    assert live.id not in selected
    assert build_live.id not in selected


def test_gc_removes_expired_outputs_and_orphans(
    db_session, project, admin_user, environment, tmp_path, monkeypatch
):
    output_root = tmp_path / "outputs"
    output_root.mkdir()
    monkeypatch.setattr(retention_service, "OUTPUT_ROOT", output_root)

    now = datetime.now(timezone.utc)
    old = now - timedelta(days=31)

    def make_request(name, status):
        bundle = _bundle(
            db_session,
            project,
            admin_user,
            environment,
            AnalysisBundleStatus.APPROVED_FOR_EXECUTION,
        )
        request = ExecutionRequest(
            project_id=project.id,
            analysis_bundle_id=bundle.id,
            name=name,
            status=status,
            requested_by_id=admin_user.id,
        )
        db_session.add(request)
        db_session.flush()
        return request

    released_request = make_request("released", ExecutionRequestStatus.COMPLETED)
    rejected_request = make_request("rejected", ExecutionRequestStatus.COMPLETED)
    pending_request = make_request("pending", ExecutionRequestStatus.COMPLETED)

    released_dir = output_root / str(released_request.id)
    rejected_dir = output_root / str(rejected_request.id)
    pending_dir = output_root / str(pending_request.id)
    for path in (released_dir, rejected_dir, pending_dir):
        path.mkdir()

    release_package = tmp_path / "releases" / "released.zip"
    release_package.parent.mkdir()
    release_package.write_bytes(b"zip")

    released = OutputSet(
        execution_request_id=released_request.id,
        status=OutputSetStatus.RELEASED,
        released_at=old,
        release_package_path=str(release_package),
    )
    rejected = OutputSet(
        execution_request_id=rejected_request.id,
        status=OutputSetStatus.REJECTED,
        rejected_at=old,
    )
    pending = OutputSet(
        execution_request_id=pending_request.id,
        status=OutputSetStatus.PENDING_REVIEW,
    )
    db_session.add_all([released, rejected, pending])
    db_session.commit()

    orphan = output_root / "unreferenced"
    orphan.mkdir()
    old_epoch = (now - timedelta(hours=25)).timestamp()
    os.utime(orphan, (old_epoch, old_epoch))

    selected = {
        output_set.id
        for output_set in retention_service.select_output_sets(db_session, now)
    }
    assert selected == {released.id, rejected.id}

    class FakeImages:
        def __init__(self):
            self.removed = []

        def remove(self, reference, force=False):
            self.removed.append(reference)

    class FakeApi:
        def __init__(self):
            self.cache_prunes = 0

        def prune_builds(self, filters=None):
            self.cache_prunes += 1
            return {"SpaceReclaimed": 0}

    class FakeClient:
        def __init__(self):
            self.images = FakeImages()
            self.api = FakeApi()

    client = FakeClient()
    report = retention_service.run_gc(
        db_session, dry_run=False, docker_client=client, now=now
    )

    assert not report.errors
    assert client.api.cache_prunes == 1
    assert not released_dir.exists()
    assert not rejected_dir.exists()
    assert pending_dir.exists()
    assert not orphan.exists()
    assert release_package.exists()
    assert db_session.get(OutputSet, released.id) is not None
    assert db_session.get(OutputSet, rejected.id) is not None


def test_gc_removes_orphaned_image_and_clears_terminal_reference(
    db_session, project, admin_user, environment, tmp_path, monkeypatch
):
    output_root = tmp_path / "outputs"
    output_root.mkdir()
    monkeypatch.setattr(retention_service, "OUTPUT_ROOT", output_root)

    image = _image(db_session, environment, "ferry/test:orphan", "f")
    bundle = _bundle(
        db_session, project, admin_user, environment, AnalysisBundleStatus.DRAFT, image
    )
    db_session.commit()

    class FakeImages:
        def __init__(self):
            self.removed = []

        def remove(self, reference, force=False):
            self.removed.append(reference)

    class FakeApi:
        def __init__(self):
            self.cache_prunes = 0

        def prune_builds(self, filters=None):
            self.cache_prunes += 1
            return {"SpaceReclaimed": 0}

    class FakeClient:
        def __init__(self):
            self.images = FakeImages()
            self.api = FakeApi()

    client = FakeClient()
    report = retention_service.run_gc(db_session, dry_run=False, docker_client=client)

    assert not report.errors
    assert client.images.removed == ["ferry/test:orphan"]
    assert db_session.get(ExecutionImage, image.id) is None
    db_session.refresh(bundle)
    assert bundle.execution_image_id is None


def test_select_images_protects_images_for_pending_execution(
    db_session, project, admin_user, environment
):
    image = _image(db_session, environment, "ferry/test:queued", "g")
    bundle = _bundle(
        db_session,
        project,
        admin_user,
        environment,
        AnalysisBundleStatus.REJECTED,
        image,
    )
    db_session.add(
        ExecutionRequest(
            project_id=project.id,
            analysis_bundle_id=bundle.id,
            name="Queued execution",
            status=ExecutionRequestStatus.PENDING,
            requested_by_id=admin_user.id,
        )
    )
    db_session.commit()

    selected = {item.id for item in retention_service.select_images(db_session)}

    assert image.id not in selected
