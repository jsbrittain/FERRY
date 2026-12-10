from types import SimpleNamespace
from unittest.mock import MagicMock

from docker.errors import ImageNotFound

from app.services.runtime_digest_service import refresh_runtime_digests


def _env(identifier: str, reference: str, digest: str = ""):
    return SimpleNamespace(
        identifier=identifier,
        image_reference=reference,
        runtime_digest=digest,
    )


def _db(envs):
    db = MagicMock()
    db.query.return_value.all.return_value = envs
    return db


def _client(images_by_ref: dict[str, str], missing: tuple[str, ...] = ()):
    images = MagicMock()

    def get(ref: str):
        if ref in missing:
            raise ImageNotFound(ref)
        return SimpleNamespace(id=images_by_ref[ref])

    images.get.side_effect = get
    return SimpleNamespace(images=images)


class TestRefreshRuntimeDigests:
    def test_records_changed_digests(self):
        envs = [
            _env("python-3.13", "ferry/python:1"),
            _env("conda", "ferry/conda:1", "sha256:old"),
        ]
        db = _db(envs)
        client = _client(
            {"ferry/python:1": "sha256:new1", "ferry/conda:1": "sha256:new2"}
        )

        updated = refresh_runtime_digests(db, client=client)

        assert updated == {"python-3.13": "sha256:new1", "conda": "sha256:new2"}
        assert envs[0].runtime_digest == "sha256:new1"
        assert envs[1].runtime_digest == "sha256:new2"
        assert db.commit.called

    def test_unchanged_digest_does_not_commit(self):
        envs = [_env("python-3.13", "ferry/python:1", "sha256:same")]
        db = _db(envs)

        updated = refresh_runtime_digests(
            db, client=_client({"ferry/python:1": "sha256:same"})
        )

        assert updated == {}
        assert not db.commit.called

    def test_missing_image_leaves_the_environment_alone(self):
        # A runtime that has not been pulled yet must not make the cache key
        # flap between "no digest" and a digest.
        envs = [_env("python-3.13", "ferry/python:1", "sha256:kept")]
        db = _db(envs)

        updated = refresh_runtime_digests(
            db, client=_client({}, missing=("ferry/python:1",))
        )

        assert updated == {}
        assert envs[0].runtime_digest == "sha256:kept"
        assert not db.commit.called

    def test_environment_without_image_reference_is_skipped(self):
        envs = [_env("custom", "")]
        db = _db(envs)
        client = _client({})

        assert refresh_runtime_digests(db, client=client) == {}
        client.images.get.assert_not_called()

    def test_rebuild_under_the_same_tag_changes_the_digest(self):
        # The whole point: same reference, different content.
        env = _env("python-3.13", "ferry/python:1", "sha256:before")
        db = _db([env])

        refresh_runtime_digests(db, client=_client({"ferry/python:1": "sha256:after"}))

        assert env.runtime_digest == "sha256:after"
