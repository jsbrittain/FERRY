"""Builder for the Nextflow execution class.

A Nextflow bundle does not install dependencies into an image; it declares the
container images its tasks run in. The build therefore has two parts:

1. build the *runtime* image — Java, Nextflow and a Docker CLI/daemon — from an
   institutional template;
2. preload the declared task images into that image's inner daemon and commit
   the result, so execution needs neither a registry nor a network.

The commit is the mechanism that makes the image set the allowlist: a job can
only run images that are already inside it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shlex
import time
import uuid
from pathlib import Path

import docker
from docker.errors import DockerException, ImageNotFound

from app.builders.base import BuildResult, EnvironmentBuilder
from app.services.nextflow_bundle import (
    ManifestError,
    declared_containers,
    read_manifest,
)

logger = logging.getLogger("builders.nextflow")

TEMPLATE_DIR = (
    Path(__file__).resolve().parent.parent.parent / "builder_templates" / "nextflow"
)

# Bump when the runtime template changes materially, so cached execution images
# are not reused across incompatible runtimes.
RUNTIME_TEMPLATE_VERSION = "2"

READY_MARKER = "FERRY_COMMIT_READY"

# Images are pulled inside the build container, which needs egress. Execution
# never does; that asymmetry is the point.
BUILD_SCRIPT = """set -e
for img in __IMAGES__; do
    echo "== pull $img"
    docker pull "$img"
done
echo "== resolved images"
for img in __IMAGES__; do
    printf '%s\\n' "$img"
    docker image inspect "$img" --format '{{.Id}} {{index .RepoDigests 0}}' || true
done
echo "== stopping inner daemon for a consistent commit"
pkill -TERM dockerd || true
i=0
while [ "$i" -lt 30 ]; do
    pgrep dockerd >/dev/null 2>&1 || break
    sleep 1
    i=$((i + 1))
done
echo __MARKER__
sleep 900
"""


def _split_ref(ref: str) -> tuple[str, str]:
    """Split an image reference into (repository, tag-or-digest)."""
    if "@" in ref:
        repo, digest = ref.split("@", 1)
        return repo, digest
    # A tag is a colon after the last slash; "host:5000/name" has no tag.
    if ":" in ref.rsplit("/", 1)[-1]:
        repo, tag = ref.rsplit(":", 1)
        return repo, tag
    return ref, "latest"


class NextflowBuilder(EnvironmentBuilder):
    def identifier(self) -> str:
        return "nextflow"

    def default_dependency_filename(self) -> str:
        return "ferry.yml"

    @classmethod
    def get_template_dockerfile(cls) -> Path:
        return TEMPLATE_DIR / "Dockerfile"

    def dependency_hash(self, bundle_path: Path) -> str:
        """Content key for the image set plus the runtime template.

        Declared references are hashed as written. Pinning by digest makes this
        a true content address; pinning by tag makes it tag-addressed, which is
        convenient but will not notice an upstream tag being repointed.
        """
        manifest = read_manifest(bundle_path)
        payload = {
            "images": sorted(manifest.images),
            "runtime_template": RUNTIME_TEMPLATE_VERSION,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode("utf-8")
        ).hexdigest()

    # ------------------------------------------------------------------ build

    def build(
        self,
        *,
        bundle_path: Path,
        dockerfile: Path,
        base_image: str,
        image_tag: str,
        timeout: int = 3600,
    ) -> BuildResult:
        if Path(dockerfile).resolve().parent != TEMPLATE_DIR.resolve():
            return BuildResult(
                success=False,
                build_log=(
                    "Custom builds are not supported for the Nextflow execution "
                    "class. Container images are declared in ferry.yml."
                ),
            )

        manifest = read_manifest(bundle_path)
        drift = self._check_declared_against_pipeline(bundle_path, manifest.images)
        if drift:
            return BuildResult(success=False, build_log=drift)

        # Committing a multi-GB execution image is slow; the docker-py default
        # read timeout (60s) is not enough for it.
        client = docker.from_env(timeout=max(600, timeout))
        started = time.time()
        log_lines: list[str] = []
        runtime_tag = f"{image_tag}-runtime"
        container = None

        try:
            try:
                client.images.get(base_image)
            except ImageNotFound:
                log_lines.append(f"[build] pulling base image {base_image}")
                client.images.pull(base_image)

            log_lines.append(f"[build] building Nextflow runtime from {TEMPLATE_DIR}")
            try:
                _, build_log = client.images.build(
                    path=str(TEMPLATE_DIR),
                    tag=runtime_tag,
                    buildargs={"BASE_IMAGE": base_image},
                    rm=True,
                    forcerm=True,
                    timeout=timeout,
                )
                for chunk in build_log:
                    if isinstance(chunk, dict):
                        msg = chunk.get("stream", "").strip()
                        if msg:
                            log_lines.append(msg)
            except DockerException as e:
                log_lines.append(f"[build] runtime image build failed: {e}")
                return self._failed(log_lines, started)

            script = BUILD_SCRIPT.replace(
                "__IMAGES__", " ".join(shlex.quote(ref) for ref in manifest.images)
            ).replace("__MARKER__", READY_MARKER)

            log_lines.append(
                f"[build] loading {len(manifest.images)} declared image(s) into the "
                f"inner daemon of a Sysbox container"
            )
            container = client.containers.run(
                runtime_tag,
                command=["bash", "-c", script],
                name=f"ferry-build-{uuid.uuid4().hex[:12]}",
                runtime="sysbox-runc",
                detach=True,
                # Build-time egress is deliberate; execution has none.
                network_mode="bridge",
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                pids_limit=2048,
            )

            if not self._wait_for_marker(container, timeout=timeout):
                logs = self._container_logs(container)
                log_lines.append("[build] image load did not complete")
                log_lines.append(logs)
                return self._failed(log_lines, started)

            load_logs = self._container_logs(container)
            log_lines.append(load_logs)

            repository, _, tag = image_tag.rpartition(":")
            log_lines.append(f"[build] committing {image_tag}")
            client.api.commit(container=container.id, repository=repository, tag=tag)

            # Confirm the commit produced a usable image before reporting success.
            client.images.get(image_tag)

        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except DockerException:
                    logger.warning("could not remove build container", exc_info=True)
            try:
                client.images.remove(runtime_tag, force=True)
            except (ImageNotFound, DockerException):
                pass

        duration = time.time() - started
        log_lines.append(f"[build] committed {image_tag} in {duration:.1f}s")
        return BuildResult(
            success=True,
            image_reference=image_tag,
            build_log="\n".join(line for line in log_lines if line),
            duration_seconds=duration,
        )

    # ----------------------------------------------------------------- helpers

    def _check_declared_against_pipeline(
        self, bundle_path: Path, images: list[str]
    ) -> str | None:
        """Fail when the pipeline asks for a tag the bundle does not declare.

        Catches the common pre-release case where ``nextflow.config`` pins a tag
        that was never published. Undeclared repositories are only warned about,
        because the scan is textual and cannot evaluate dynamic references.
        """
        try:
            requested = declared_containers(bundle_path)
        except OSError:
            return None

        declared_by_repo: dict[str, list[str]] = {}
        for ref in images:
            repo, tag = _split_ref(ref)
            declared_by_repo.setdefault(repo, []).append(tag)

        for ref in requested:
            repo, tag = _split_ref(ref)
            if repo not in declared_by_repo:
                logger.warning(
                    "nextflow.config references %s, which ferry.yml does not "
                    "declare; the task will fail at execution unless the image "
                    "is preloaded another way",
                    ref,
                )
                continue
            if tag not in declared_by_repo[repo]:
                declared = ", ".join(f"{repo}:{t}" for t in declared_by_repo[repo])
                return (
                    f"The pipeline asks for {repo}:{tag}, but ferry.yml declares "
                    f"{declared}. Declare the image the pipeline will actually "
                    f"request, or update the pin in nextflow.config."
                )
        return None

    def _wait_for_marker(self, container, *, timeout: int) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            container.reload()
            if READY_MARKER in self._container_logs(container):
                return True
            if container.status not in ("created", "running"):
                return False
            time.sleep(3)
        return False

    @staticmethod
    def _container_logs(container) -> str:
        try:
            return (container.logs() or b"").decode(errors="replace")
        except DockerException:  # pragma: no cover - daemon race
            return ""

    @staticmethod
    def _failed(log_lines: list[str], started: float) -> BuildResult:
        return BuildResult(
            success=False,
            build_log="\n".join(line for line in log_lines if line),
            duration_seconds=time.time() - started,
        )


__all__ = ["NextflowBuilder", "ManifestError"]
