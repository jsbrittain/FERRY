from unittest.mock import patch

import pytest

from app.builders.base import (
    BuildHeadroomError,
    BuildResult,
    EnvironmentBuilder,
    check_build_headroom,
)


class TestBuildResult:
    def test_defaults(self):
        r = BuildResult()
        assert r.success is True
        assert r.image_reference == ""
        assert r.build_log == ""
        assert r.duration_seconds == 0.0

    def test_success_false(self):
        r = BuildResult(success=False, build_log="missing requirements.txt")
        assert r.success is False
        assert r.build_log == "missing requirements.txt"

    def test_all_fields(self):
        r = BuildResult(
            success=True,
            image_reference="ferry/builds/python-3.13:abc123",
            build_log="Step 1: ...",
            duration_seconds=12.5,
        )
        assert r.success is True
        assert r.image_reference == "ferry/builds/python-3.13:abc123"
        assert r.build_log == "Step 1: ..."
        assert r.duration_seconds == 12.5


class TestEnvironmentBuilder:
    def test_abc_cannot_be_instantiated(self):
        with pytest.raises(TypeError):
            EnvironmentBuilder()  # type: ignore


class TestBuildHeadroom:
    @patch("app.builders.base.disk_status")
    def test_passes_when_above_the_floor(self, mock_disk_status):
        from types import SimpleNamespace

        mock_disk_status.return_value = SimpleNamespace(
            ok=True, free_gb=42.0, minimum_gb=5
        )
        check_build_headroom()  # must not raise

    @patch("app.builders.base.disk_status")
    def test_raises_below_the_floor(self, mock_disk_status):
        from types import SimpleNamespace

        mock_disk_status.return_value = SimpleNamespace(
            ok=False, free_gb=1.2, minimum_gb=5
        )
        with pytest.raises(BuildHeadroomError) as exc:
            check_build_headroom()
        # The message has to say what happened and what to do about it.
        assert "1.2 GB" in str(exc.value)
        assert "below the 5 GB floor" in str(exc.value)
