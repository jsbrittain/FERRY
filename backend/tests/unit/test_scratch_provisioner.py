"""Unit tests for the host scratch provisioner's per-job groups.

The provisioner is a script rather than a package, so it is loaded by path.
Changing ownership needs root, which tests do not have; ``os.chown`` is recorded
instead. The checks that matter — every job gets its own group, the directories
are not world-accessible, and a reused allocation keeps its group — are asserted
directly.
"""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[3] / "scripts" / "ferry-storage-provisioner.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("ferry_storage_provisioner", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def provisioner(tmp_path, monkeypatch):
    module = _load()
    monkeypatch.setattr(module.Provisioner, "_xfs_quota", lambda *a, **k: None)
    chowns = []
    monkeypatch.setattr(
        module.os, "chown", lambda path, uid, gid: chowns.append((Path(path), uid, gid))
    )
    (tmp_path / "scratch").mkdir()
    instance = module.Provisioner(
        root=tmp_path / "scratch",
        max_mb=1024,
        min_free_mb=0,
        state_path=tmp_path / "state.json",
    )
    instance.chowns = chowns
    return instance


class TestGidAllocation:
    def test_each_job_gets_its_own_group(self, provisioner):
        first = provisioner.allocate("request-1", 128)
        second = provisioner.allocate("request-2", 128)

        assert first["gid"] >= 300000
        assert second["gid"] == first["gid"] + 1

    def test_layout_is_group_owned_and_not_world_accessible(self, provisioner):
        allocation = provisioner.allocate("request-1", 128)
        gid = allocation["gid"]
        root = Path(allocation["path"])

        for name in ("work", "output", "docker"):
            directory = root / name
            assert directory.is_dir()
            mode = directory.stat().st_mode & 0o7777
            assert mode == 0o2770, f"{name} mode is {oct(mode)}"
            assert (directory, -1, gid) in provisioner.chowns

    def test_reuse_keeps_the_group_and_repairs_the_layout(self, provisioner):
        first = provisioner.allocate("request-1", 128)
        (Path(first["path"]) / "work").chmod(0o777)

        again = provisioner.allocate("request-1", 128)

        assert again["gid"] == first["gid"]
        mode = (Path(again["path"]) / "work").stat().st_mode & 0o7777
        assert mode == 0o2770

    def test_workflow_class_scratch_is_shared(self, provisioner):
        # Sysbox rejects a supplementary group whose gid is not mapped in the
        # container's user namespace, so the workflow class keeps accessible
        # scratch; its boundary is the namespace, not POSIX permissions.
        allocation = provisioner.allocate("request-1", 128, shared=True)

        mode = (Path(allocation["path"]) / "work").stat().st_mode & 0o7777
        assert mode == 0o777
        # The group is not applied: an unmapped gid cannot carry a setgid bit
        # inside the workflow container's user namespace.
        assert not any(gid != -1 for _, _, gid in provisioner.chowns)

    def test_allocation_without_a_group_is_upgraded(self, provisioner):
        # State written before per-job groups has no gid, and its directories
        # were world-writable.
        first = provisioner.allocate("request-1", 128)
        path = Path(first["path"])
        provisioner.state["allocations"]["request-1"].pop("gid")
        (path / "work").chmod(0o777)

        again = provisioner.allocate("request-1", 128)

        assert again["gid"] >= 300000
        assert again["gid"] != first["gid"]
        mode = (path / "work").stat().st_mode & 0o7777
        assert mode == 0o2770
