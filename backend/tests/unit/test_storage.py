from pathlib import Path
from types import SimpleNamespace

from app.core import storage


def test_disk_status_uses_configured_floor(tmp_path, monkeypatch):
    monkeypatch.setattr(
        storage.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(total=100, used=20, free=20 * 1024**3),
    )

    status = storage.disk_status(tmp_path, minimum_gb=10)

    assert status.path == tmp_path
    assert status.free_gb == 20
    assert status.minimum_gb == 10
    assert status.ok is True


def test_disk_status_is_low_below_floor(tmp_path, monkeypatch):
    monkeypatch.setattr(
        storage.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(total=100, used=98, free=2 * 1024**3),
    )

    status = storage.disk_status(tmp_path, minimum_gb=5)

    assert status.free_gb == 2
    assert status.ok is False


def test_missing_path_uses_existing_ancestor(tmp_path, monkeypatch):
    missing = tmp_path / "not-created" / "outputs"
    seen = {}

    def fake_disk_usage(path):
        seen["path"] = path
        return SimpleNamespace(total=100, used=0, free=10 * 1024**3)

    monkeypatch.setattr(storage.shutil, "disk_usage", fake_disk_usage)

    status = storage.disk_status(missing, minimum_gb=5)

    assert seen["path"] == Path(tmp_path)
    assert status.path == Path(tmp_path)
