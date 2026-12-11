import hashlib
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.builders.python import PythonBuilder


class TestPythonBuilder:
    def setup_method(self):
        self.builder = PythonBuilder()

    def test_identifier(self):
        assert self.builder.identifier() == "python"

    def test_default_dependency_filename(self):
        assert self.builder.default_dependency_filename() == "requirements.txt"

    def test_get_template_dockerfile(self):
        path = PythonBuilder.get_template_dockerfile()
        assert path.name == "Dockerfile"
        assert path.exists()

    def test_dependency_hash_with_requirements(self):
        with tempfile.TemporaryDirectory() as tmp:
            req_path = Path(tmp) / "requirements.txt"
            req_path.write_text("numpy>=1.24\npandas>=2.0\n")
            expected = hashlib.sha256(req_path.read_bytes()).hexdigest()
            result = self.builder.dependency_hash(Path(tmp))
            assert result == expected
            assert len(result) == 64

    def test_dependency_hash_missing_requirements(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.builder.dependency_hash(Path(tmp))
            assert result == hashlib.sha256(b"").hexdigest()

    def test_dependency_hash_empty_requirements_is_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "requirements.txt").write_text("")
            result = self.builder.dependency_hash(Path(tmp))
            assert result == hashlib.sha256(b"").hexdigest()

    @patch("app.builders.python.docker_client")
    @patch("app.builders.python.shutil.copy2")
    def test_build_copies_template_and_requirements(
        self, mock_copy2, mock_docker_client
    ):
        mock_client = MagicMock()
        mock_image = MagicMock()
        mock_image.tags = ["ferry/builds/test:abc"]
        mock_client.images.build.return_value = (mock_image, [])
        mock_client.images.get.return_value = None
        mock_docker_client.return_value = mock_client

        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp)
            (bundle_path / "requirements.txt").write_text("numpy")
            dockerfile = PythonBuilder.get_template_dockerfile()

            result = self.builder.build(
                bundle_path=bundle_path,
                dockerfile=dockerfile,
                base_image="ferry/python-3.13:latest",
                image_tag="ferry/builds/test:abc",
            )

        assert result.image_reference == "ferry/builds/test:abc"
        assert result.duration_seconds >= 0
        mock_client.images.build.assert_called_once()

    @patch("app.builders.python.check_build_headroom")
    @patch("app.builders.python.docker_client")
    def test_build_aborts_when_disk_headroom_is_lost(
        self, mock_docker_client, mock_check_headroom
    ):
        from app.builders.base import BuildHeadroomError

        mock_check_headroom.side_effect = BuildHeadroomError("disk floor reached")
        mock_client = MagicMock()
        mock_client.images.build.return_value = (MagicMock(), [{"stream": "Step 1/1"}])
        mock_client.images.get.return_value = None
        mock_docker_client.return_value = mock_client

        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp)
            (bundle_path / "requirements.txt").write_text("numpy")
            result = self.builder.build(
                bundle_path=bundle_path,
                dockerfile=PythonBuilder.get_template_dockerfile(),
                base_image="ferry/python-3.13:latest",
                image_tag="ferry/builds/test:abc",
            )

        # A build that crosses the floor must fail even though Docker would have
        # completed it: the final image size is not a bound on transient use.
        assert result.success is False
        assert "disk floor reached" in result.build_log

    @patch("app.builders.python.docker_client")
    def test_build_handles_docker_exception(self, mock_docker_client):
        mock_client = MagicMock()
        from docker.errors import DockerException

        mock_client.images.build.side_effect = DockerException("build failed")
        mock_client.images.get.return_value = None
        mock_docker_client.return_value = mock_client

        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp)
            (bundle_path / "requirements.txt").write_text("numpy")
            dockerfile = PythonBuilder.get_template_dockerfile()

            result = self.builder.build(
                bundle_path=bundle_path,
                dockerfile=dockerfile,
                base_image="ferry/python-3.13:latest",
                image_tag="ferry/builds/test:abc",
            )

        assert result.success is False
        assert "build failed" in result.build_log

    @patch("app.builders.python.shutil.rmtree")
    @patch("app.builders.python.docker_client")
    def test_build_without_requirements_uses_runtime_packages(
        self, mock_docker_client, mock_rmtree
    ):
        """The dependency file is optional: absence means "no extra packages".

        The template copies requirements.txt unconditionally, so an empty one is
        generated for the build context.
        """
        mock_client = MagicMock()
        mock_image = MagicMock()
        mock_image.tags = ["ferry/builds/test:abc"]
        mock_client.images.build.return_value = (mock_image, [])
        mock_client.images.get.return_value = None
        mock_docker_client.return_value = mock_client

        with tempfile.TemporaryDirectory() as tmp:
            result = self.builder.build(
                bundle_path=Path(tmp),
                dockerfile=PythonBuilder.get_template_dockerfile(),
                base_image="ferry/python-3.13:3.13.18",
                image_tag="ferry/builds/test:abc",
            )

        assert result.success is True
        context = Path(mock_client.images.build.call_args.kwargs["path"])
        assert (context / "requirements.txt").read_bytes() == b""
        assert "no requirements.txt" in result.build_log

    def test_build_raises_when_dockerfile_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp)
            (bundle_path / "requirements.txt").write_text("numpy")
            missing_dockerfile = Path(tmp) / "nonexistent.Dockerfile"
            with pytest.raises(RuntimeError, match="Dockerfile not found"):
                self.builder.build(
                    bundle_path=bundle_path,
                    dockerfile=missing_dockerfile,
                    base_image="ferry/python-3.13:latest",
                    image_tag="ferry/builds/test:abc",
                )

    @patch("app.builders.python.docker_client")
    @patch("app.builders.python.shutil.copy2")
    def test_build_cleans_up_context_on_success(self, mock_copy2, mock_docker_client):
        mock_client = MagicMock()
        mock_image = MagicMock()
        mock_image.tags = ["test:tag"]
        mock_client.images.build.return_value = (mock_image, [])
        mock_client.images.get.return_value = None
        mock_docker_client.return_value = mock_client

        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp)
            (bundle_path / "requirements.txt").write_text("numpy")
            dockerfile = PythonBuilder.get_template_dockerfile()
            self.builder.build(
                bundle_path=bundle_path,
                dockerfile=dockerfile,
                base_image="ferry/python-3.13:latest",
                image_tag="test:tag",
            )

    @patch("app.builders.python.docker_client")
    @patch("app.builders.python.shutil.copy2")
    def test_build_with_custom_dockerfile(self, mock_copy2, mock_docker_client):
        mock_client = MagicMock()
        mock_image = MagicMock()
        mock_image.tags = ["ferry/builds/test:custom"]
        mock_client.images.build.return_value = (mock_image, [])
        mock_client.images.get.return_value = None
        mock_docker_client.return_value = mock_client

        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp)
            (bundle_path / "requirements.txt").write_text("numpy")
            custom_df = bundle_path / "my.Dockerfile"
            custom_df.write_text("FROM custom-base\nRUN echo hello")

            result = self.builder.build(
                bundle_path=bundle_path,
                dockerfile=custom_df,
                base_image="ferry/python-3.13:latest",
                image_tag="ferry/builds/test:custom",
            )

        assert result.image_reference == "ferry/builds/test:custom"
        assert result.success
        mock_client.images.build.assert_called_once()

    @patch("app.builders.python.docker_client")
    @patch("app.builders.python.shutil.copy2")
    def test_build_applies_network_policy(self, mock_copy2, mock_docker_client):
        from app.core.config import settings

        mock_client = MagicMock()
        mock_image = MagicMock()
        mock_image.tags = ["ferry/builds/test:abc"]
        mock_client.images.build.return_value = (mock_image, [])
        mock_client.images.get.return_value = None
        mock_docker_client.return_value = mock_client

        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp)
            (bundle_path / "requirements.txt").write_text("numpy")
            self.builder.build(
                bundle_path=bundle_path,
                dockerfile=PythonBuilder.get_template_dockerfile(),
                base_image="ferry/python-3.13:latest",
                image_tag="ferry/builds/test:abc",
            )

        _, kwargs = mock_client.images.build.call_args
        assert kwargs["network_mode"] == settings.build_network_mode
