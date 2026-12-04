"""Builder for the Nextflow execution class.

The runtime image belongs to the execution environment: it is built locally from
the environment's artefact directory (pinned Nextflow version, nested Docker
daemon, FERRY entrypoint). This builder does not build a runtime.

What it does build is the *execution image*: the environment runtime with the
container images the bundle declares preloaded into its inner daemon, committed
back into a single image. That commit is what makes the image set the allowlist
— a job can only run images that are already inside it, because execution has no
network to obtain anything else.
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
from docker.types import LogConfig

from app.builders.base import BuildResult, EnvironmentBuilder
from app.execution.util import truncation_note
from app.services.nextflow_bundle import (
    ManifestError,
    declared_containers,
    read_manifest,
)

logger = logging.getLogger("builders.nextflow")

READY_MARKER = "FERRY_COMMIT_READY"
MAX_BUILD_LOG_BYTES = 1024 * 1024
BUILD_LOG_CONFIG = LogConfig(
    type="json-file",
    config={"max-size": "10m", "max-file": "3"},
)

# Images are pulled inside the build container, which needs egress. Execution
# never does; that asymmetry is the point.
BUILD_SCRIPT = """set -e
mkdir -p /opt/ferry
for img in __IMAGES__; do
    echo "== pull $img"
    docker pull "$img"
done
echo "== resolved images"
for img in __IMAGES__; do
    printf '%s\\n' "$img"
    docker image inspect "$img" --format '{{.Id}} {{index .RepoDigests 0}}' || true
done
echo "== saving task image tarball"
docker save __IMAGES__ | gzip -1 > /opt/ferry/images.tar.gz
echo "== stopping inner daemon for a consistent commit"
pkill -TERM dockerd || true
i=0
while [ "$i" -lt 30 ]; do
    pgrep dockerd >/dev/null 2>&1 || break
    sleep 1
    i=$((i + 1))
done
# The data root is rebuilt into quota-backed scratch at execution time; do not
# bake a duplicate copy into the execution image.
rm -rf /var/lib/docker/* || true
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
    def get_template_dockerfile(cls) -> Path | None:
        # The runtime is the execution environment's own image, not a template.
        return None

    def dependency_hash(self, bundle_path: Path) -> str:
        """Content key for the declared image set.

        Declared references are hashed as written. Pinning by digest makes this
        a true content address; pinning by tag makes it tag-addressed, which is
        convenient but will not notice an upstream tag being repointed.
        """
        manifest = read_manifest(bundle_path)
        # Increment the pack version when the image layout changes so cached
        # execution images are not reused with a stale runtime layout.
        payload = {"images": sorted(manifest.images), "pack_version": 3}
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode("utf-8")
        ).hexdigest()

    # ------------------------------------------------------------------ build

    def build(
        self,
        *,
        bundle_path: Path,
        dockerfile: Path | None,
        base_image: str,
        image_tag: str,
        timeout: int = 3600,
    ) -> BuildResult:
        if dockerfile is not None and Path(dockerfile).parent == Path(bundle_path):
            return BuildResult(
                success=False,
                build_log=(
                    "Custom builds are not supported for the Nextflow execution "
                    "class. Container images are declared in ferry.yml and the "
                    "runtime is provided by the execution environment."
                ),
            )

        manifest = read_manifest(bundle_path)
        drift = self._check_declared_against_pipeline(bundle_path, manifest.images)
        if drift:
            return BuildResult(success=False, build_log=drift)

        started = time.time()
        log_lines = [f"[build] runtime image: {base_image}"]
        client = docker.from_env(timeout=max(600, timeout))
        container = None

        # Distinguish "this host cannot run the workflow class" from "the build
        # failed". The acceptance test skips on the former and fails on the
        # latter; without a marker it cannot tell them apart.
        if "sysbox-runc" not in (client.info().get("Runtimes") or {}):
            return BuildResult(
                success=False,
                build_log=(
                    "SYSBOX_RUNTIME_UNAVAILABLE: the Sysbox runtime is not "
                    "registered with Docker, so the workflow execution class "
                    "cannot run. Install it with scripts/setup-sysbox.sh."
                ),
            )

        try:
            client.images.get(base_image)
        except ImageNotFound:
            return BuildResult(
                success=False,
                build_log=(
                    f"Execution environment image '{base_image}' is not available "
                    "locally. Build environment images with scripts/bootstrap.sh "
                    "(or scripts/upgrade.sh) before approving Nextflow bundles."
                ),
            )

        try:
            script = BUILD_SCRIPT.replace(
                "__IMAGES__", " ".join(shlex.quote(ref) for ref in manifest.images)
            ).replace("__MARKER__", READY_MARKER)

            log_lines.append(
                f"[build] loading {len(manifest.images)} declared image(s) into the "
                f"inner daemon of a Sysbox container"
            )
            container = client.containers.run(
                base_image,
                command=["bash", "-c", script],
                name=f"ferry-build-{uuid.uuid4().hex[:12]}",
                runtime="sysbox-runc",
                detach=True,
                # Build-time egress is deliberate; execution has none.
                network_mode="bridge",
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                pids_limit=2048,
                # The build log is captured into the database; bound Docker's
                # own log file as well as the copy FERRY keeps.
                log_config=BUILD_LOG_CONFIG,
            )

            if not self._wait_for_marker(container, timeout=timeout):
                log_lines.append("[build] image load did not complete")
                log_lines.append(self._container_logs(container))
                return self._failed(log_lines, started)

            log_lines.append(self._container_logs(container))

            repository, _, tag = image_tag.rpartition(":")
            log_lines.append(f"[build] committing {image_tag}")
            client.api.commit(container=container.id, repository=repository, tag=tag)

            # Confirm the commit produced a usable image before reporting success.
            committed = client.images.get(image_tag)

        except DockerException as e:
            log_lines.append(f"[build] failed: {e}")
            return self._failed(log_lines, started)
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except DockerException:
                    logger.warning("could not remove build container", exc_info=True)

        duration = time.time() - started
        attrs = getattr(committed, "attrs", {}) or {}
        size_bytes = int(attrs.get("Size", 0) or 0)
        log_lines.append(
            f"[build] committed {image_tag} in {duration:.1f}s ({size_bytes} bytes)"
        )
        return BuildResult(
            success=True,
            image_reference=image_tag,
            build_log="\n".join(line for line in log_lines if line),
            duration_seconds=duration,
            image_size_bytes=size_bytes,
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
            # Deliberately non-streaming: the build container may still be
            # running, and a log stream would follow it until exit instead of
            # returning the logs produced so far. The container's Docker log
            # is bounded by BUILD_LOG_CONFIG, so this read is bounded too.
            raw = container.logs() or b""
        except DockerException:  # pragma: no cover - daemon race
            return ""

        if isinstance(raw, str):
            raw = raw.encode()
        truncated = len(raw) > MAX_BUILD_LOG_BYTES
        text = raw[:MAX_BUILD_LOG_BYTES].decode(errors="replace")
        if not truncated:
            return text
        note = truncation_note("build log", MAX_BUILD_LOG_BYTES)
        return f"{text.rstrip()}\n{note}\n" if text else f"{note}\n"

    @staticmethod
    def _failed(log_lines: list[str], started: float) -> BuildResult:
        return BuildResult(
            success=False,
            build_log="\n".join(line for line in log_lines if line),
            duration_seconds=time.time() - started,
        )


__all__ = ["NextflowBuilder", "ManifestError"]
