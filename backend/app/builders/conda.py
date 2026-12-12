import hashlib
import logging
import shutil
import tempfile
import time
from pathlib import Path

import requests
from docker.errors import DockerException, ImageNotFound

from app.builders.base import (
    BUILD_HEADROOM_CHECK_SECONDS,
    BuildHeadroomError,
    BuildResult,
    EnvironmentBuilder,
    check_build_headroom,
)
from app.builders.sandbox import (
    capture_resolved_dependencies,
    docker_client,
    dockerfile_build_kwargs,
    resolve_build_policy,
)

logger = logging.getLogger("builders.conda")

TEMPLATE_DIR = (
    Path(__file__).resolve().parent.parent.parent / "builder_templates" / "conda"
)
DOCKERFILE_NAME = "Dockerfile"
DEPENDENCY_FILES = ["environment.yml", "environment.yaml"]
TEMPLATE_DEPENDENCY_NAME = "environment.yml"


class CondaBuilder(EnvironmentBuilder):
    def identifier(self) -> str:
        return "conda"

    def dependency_hash(self, bundle_path: Path) -> str:
        for name in DEPENDENCY_FILES:
            dep_file = bundle_path / name
            if dep_file.exists() and dep_file.is_file():
                return hashlib.sha256(dep_file.read_bytes()).hexdigest()
        return hashlib.sha256(b"").hexdigest()

    def default_dependency_filename(self) -> str:
        return DEPENDENCY_FILES[0]

    @classmethod
    def get_template_dockerfile(cls) -> Path:
        return TEMPLATE_DIR / DOCKERFILE_NAME

    def build(
        self,
        *,
        bundle_path: Path,
        dockerfile: Path,
        base_image: str,
        image_tag: str,
        timeout: int = 3600,
    ) -> BuildResult:
        if not dockerfile.exists():
            raise RuntimeError(f"Dockerfile not found: {dockerfile}")

        # The dependency file is optional: without it the analysis uses the
        # micromamba base environment. The template copies the file
        # unconditionally, so a minimal empty definition is supplied instead.
        dep_path: Path | None = None
        for name in DEPENDENCY_FILES:
            candidate = bundle_path / name
            if candidate.exists() and candidate.is_file():
                dep_path = candidate
                break

        context_dir = Path(tempfile.mkdtemp(prefix="ferry-build-"))
        try:
            shutil.copy2(str(dockerfile), str(context_dir / DOCKERFILE_NAME))
            if dep_path is not None:
                shutil.copy2(str(dep_path), str(context_dir / TEMPLATE_DEPENDENCY_NAME))
            else:
                (context_dir / TEMPLATE_DEPENDENCY_NAME).write_text(
                    "name: base\nchannels:\n  - conda-forge\ndependencies: []\n"
                )

            policy = resolve_build_policy()
            client = docker_client(policy)
            try:
                client.images.get(base_image)
            except ImageNotFound:
                logger.info("Pulling base image: %s", base_image)
                client.images.pull(base_image)

            start = time.time()
            if dep_path is not None:
                dependency_note = f"[build] installing packages from {dep_path.name}"
            else:
                dependency_note = (
                    "[build] no environment.yml: using the micromamba base environment"
                )
            build_log_lines: list[str] = [
                f"[build] sandbox={policy.sandbox} network={policy.network_mode} "
                f"limits_applied={policy.limits_applied}",
                dependency_note,
            ]
            try:
                image, log_gen = client.images.build(
                    path=str(context_dir),
                    tag=image_tag,
                    buildargs={"BASE_IMAGE": base_image},
                    rm=True,
                    forcerm=True,
                    timeout=timeout,
                    **dockerfile_build_kwargs(policy),
                )
                last_headroom_check = 0.0
                for chunk in log_gen:
                    if isinstance(chunk, dict):
                        msg = chunk.get("stream", "")
                        if msg:
                            build_log_lines.append(msg.strip())
                    now = time.monotonic()
                    if now - last_headroom_check >= BUILD_HEADROOM_CHECK_SECONDS:
                        last_headroom_check = now
                        try:
                            if policy.headroom_check:
                                check_build_headroom()
                        except BuildHeadroomError as exc:
                            try:
                                log_gen.close()
                            except Exception:  # pragma: no cover - best effort
                                logger.warning("could not close build stream")
                            build_log_lines.append(str(exc))
                            return BuildResult(
                                success=False,
                                build_log="\n".join(build_log_lines),
                                duration_seconds=time.time() - start,
                            )
            except DockerException as e:
                duration = time.time() - start
                build_log = (
                    "\n".join(build_log_lines + [f"ERROR: {e}"])
                    if build_log_lines
                    else str(e)
                )
                return BuildResult(
                    success=False,
                    build_log=build_log,
                    duration_seconds=duration,
                )
            except requests.exceptions.Timeout:
                duration = time.time() - start
                return BuildResult(
                    success=False,
                    build_log=f"Build timed out after {timeout} seconds",
                    duration_seconds=duration,
                )

            duration = time.time() - start
            ref = image.tags[0] if image.tags else image_tag
            attrs = getattr(image, "attrs", {}) or {}
            size_bytes = int(attrs.get("Size", 0) or 0)
            image_digest = getattr(image, "id", "") or ""
            resolved = capture_resolved_dependencies(
                client,
                image_digest or image_tag,
                builder_type="conda",
                policy=policy,
            )
            build_log_lines.append(f"[build] image digest: {image_digest or 'unknown'}")
            build_log_lines.append(
                f"[build] resolved dependencies: {len(resolved.get('entries', []))}"
            )
            return BuildResult(
                image_reference=ref,
                build_log="\n".join(build_log_lines),
                duration_seconds=duration,
                image_size_bytes=size_bytes,
                image_digest=image_digest,
                resolved_dependencies=resolved,
            )
        finally:
            shutil.rmtree(context_dir, ignore_errors=True)
