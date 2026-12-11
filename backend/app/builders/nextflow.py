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
import time
import uuid
from pathlib import Path

from docker.errors import DockerException, ImageNotFound
from docker.types import LogConfig

from app.builders.base import (
    BuildHeadroomError,
    BuildResult,
    EnvironmentBuilder,
    check_build_headroom,
)
from app.builders.sandbox import (
    container_run_kwargs,
    docker_client,
    resolve_build_policy,
)
from app.core.config import settings
from app.execution.platform_policy import (
    allowed_platforms,
    candidate_platforms,
    emulated_platform,
    native_platform,
    normalize_platform,
)
from app.execution.util import truncation_note
from app.services.nextflow_bundle import (
    ManifestError,
    declared_containers,
    declared_platforms,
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
#
# Resolution happens before this script starts, but the script verifies the
# architecture Docker actually produced. `docker pull --platform` is not a
# guarantee: a registry with a single manifest can return that manifest for any
# requested platform, so the post-pull inspection is the source of truth.
BUILD_SCRIPT = """set -eo pipefail
mkdir -p /opt/ferry
while IFS='|' read -r img platform allowed known; do
    [ -z "$img" ] && continue
    echo "== pull $img ($platform)"
    docker pull --platform "$platform" "$img"
    resolved=$(docker image inspect "$img" --format '{{.Os}}/{{.Architecture}}')
    if [ -z "$resolved" ] || [ "$resolved" = "/" ]; then
        # Docker's containerd image store keeps a multi-platform tag as an OCI
        # index, and `docker image inspect` reports no platform for it. When the
        # registry already published the platform list, the requested platform
        # is the platform that will run, so record that. Without registry
        # metadata (a single-manifest image) an empty result is unverifiable.
        if [ "$known" = "1" ]; then
            resolved="$platform"
        else
            echo "FERRY_PLATFORM_UNVERIFIABLE|$img|$platform"
            exit 1
        fi
    fi
    case " $allowed " in
        *" $resolved "*) ;;
        *)
            echo "FERRY_PLATFORM_UNSUPPORTED|$img|$resolved|$allowed"
            exit 1
            ;;
    esac
    digest=$(docker image inspect "$img" --format '{{index .RepoDigests 0}}')
    echo "FERRY_IMAGE_PLATFORM|$img|$resolved"
    echo "FERRY_IMAGE_DIGEST|$img|$digest"
done <<'FERRY_IMAGE_SPECS'
__SPECS__
FERRY_IMAGE_SPECS
if [ "__HELPER__" = "1" ]; then
    echo "== pulling native QEMU helper and emulation probe images"
    docker pull __HELPER_IMAGE__
    docker tag __HELPER_IMAGE__ __HELPER_TAG__
    docker pull --platform linux/amd64 __PROBE_IMAGE__
    docker tag __PROBE_IMAGE__ __PROBE_TAG__
fi
# Each image is saved separately, scoped to the platform it will run at. A
# single `docker save` cannot do this: its --platform filter applies to every
# image, and saving a multi-platform tag without it fails because the index
# references blobs for platforms that were never pulled.
echo "== saving task image tarballs"
mkdir -p /opt/ferry/image-tars
n=0
save_image() {
    n=$((n + 1))
    if [ -n "${2:-}" ]; then
        docker save --platform "$2" -o "/opt/ferry/image-tars/$n.tar" "$1"
    else
        docker save -o "/opt/ferry/image-tars/$n.tar" "$1"
    fi
}
while IFS='|' read -r img platform allowed known; do
    [ -z "$img" ] && continue
    save_image "$img" "$platform"
done <<'FERRY_IMAGE_SPECS'
__SPECS__
FERRY_IMAGE_SPECS
if [ "__HELPER__" = "1" ]; then
    # The helper is pulled for the host's own platform; the probe is amd64-only.
    save_image __HELPER_TAG__ ""
    save_image __PROBE_TAG__ linux/amd64
fi
tar czf /opt/ferry/images.tar.gz -C /opt/ferry/image-tars .
rm -rf /opt/ferry/image-tars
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

HELPER_IMAGE = "busybox:1.36"
HELPER_TAG = "ferry/qemu-helper:local"
# Native amd64 probe used by the workflow entrypoint to decide whether the
# host already provides emulation (OrbStack) or the Sysbox-private binfmt
# helper is required (Multipass and native Linux).
PROBE_IMAGE = "amd64/busybox:1.36"
PROBE_TAG = "ferry/emulation-probe:local"


def emulation_note(
    specs: list[tuple[str, str, list[str], list[str] | None]], native: str
) -> str | None:
    """Build-log note when any declared image will run under emulation.

    Emulation is transparent when it works and easy to underestimate when it is
    slow, so the cost is stated where the researcher reads the build result.
    """
    native = normalize_platform(native)
    emulated = sorted(
        {
            normalize_platform(selected)
            for _, selected, _, _ in specs
            if normalize_platform(selected) != native
        }
    )
    if not emulated:
        return None
    return (
        f"[build] image platform(s) running under emulation: "
        f"{', '.join(emulated)}. CPU-bound tasks are typically several times "
        f"slower than native; see the execution-environment guide before "
        f"sizing a run."
    )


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

        The pipeline configuration is part of the key because it decides which
        images tasks request and which platform they ask for. Without it, a
        changed ``nextflow.config`` would reuse an execution image built for the
        previous one — and the pre-build checks that read it would be skipped
        along with the build.
        """
        manifest = read_manifest(bundle_path)
        config = bundle_path / "nextflow.config"
        config_digest = (
            hashlib.sha256(config.read_bytes()).hexdigest() if config.is_file() else ""
        )
        # Increment the pack version when the image layout changes so cached
        # execution images are not reused with a stale runtime layout.
        payload = {
            "images": sorted(manifest.images),
            # Per-image pins change which platform each image is preloaded at,
            # so they are part of the content key.
            "platforms": sorted(manifest.platforms.items()),
            "platform": manifest.platform,
            "native": native_platform(),
            "emulation_enabled": settings.execution_emulation_enabled,
            "emulated_platform": emulated_platform(),
            "nextflow_config": config_digest,
            "pack_version": 10,
        }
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
        policy = resolve_build_policy()
        log_lines.append(
            f"[build] sandbox: runtime=sysbox-runc network={policy.network_mode} "
            f"daemon={policy.docker_host or 'default'} "
            f"mem={policy.mem_limit or 'unbounded'} "
            f"cpus={policy.nano_cpus / 1e9 if policy.nano_cpus else 'unbounded'} "
            f"pids={policy.pids_limit or 'unbounded'}"
        )
        client = docker_client(policy, timeout=max(600, timeout))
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

        native = self._host_platform(client)
        specs, error = self._resolve_image_platforms(
            client, manifest.images, manifest.platform, native, manifest.platforms
        )
        if error is not None:
            log_lines.append(f"[build] platform resolution failed: {error}")
            return self._failed(log_lines, started)

        helper_needed = (
            any(
                selected != native or platforms is None
                for _, selected, _, platforms in specs
            )
            and settings.execution_emulation_enabled
        )
        spec_text = "\n".join(
            # known=1 when the registry published a platform list, so the
            # container script can trust the requested platform if the daemon
            # keeps the tag as an index and reports no platform of its own.
            f"{ref}|{selected}|{' '.join(allowed)}|"
            f"{'1' if platforms is not None else '0'}"
            for ref, selected, allowed, platforms in specs
        )
        log_lines.append(
            "[build] resolved platforms: "
            + ", ".join(f"{ref}={selected}" for ref, selected, _, _ in specs)
        )

        native_platform_value = normalize_platform(native)
        note = emulation_note(specs, native_platform_value)
        if note:
            log_lines.append(note)

        conflict, warning = self._check_platform_conflicts(bundle_path, manifest, specs)
        if warning:
            log_lines.append(warning)
        if conflict:
            log_lines.append(f"[build] platform resolution failed: {conflict}")
            return self._failed(log_lines, started)

        try:
            script = (
                BUILD_SCRIPT.replace("__SPECS__", spec_text)
                .replace("__HELPER__", "1" if helper_needed else "0")
                .replace("__HELPER_IMAGE__", HELPER_IMAGE)
                .replace("__HELPER_TAG__", HELPER_TAG)
                .replace("__PROBE_IMAGE__", PROBE_IMAGE)
                .replace("__PROBE_TAG__", PROBE_TAG)
                .replace("__MARKER__", READY_MARKER)
            )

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
                # Build-time egress is deliberate; execution has none. The
                # network and resource bounds come from the build policy.
                **container_run_kwargs(policy, client=client),
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                # The build log is captured into the database; bound Docker's
                # own log file as well as the copy FERRY keeps.
                log_config=BUILD_LOG_CONFIG,
            )

            if not self._wait_for_marker(
                container, timeout=timeout, headroom_check=policy.headroom_check
            ):
                log_lines.append("[build] image load did not complete")
                log_lines.append(self._container_logs(container))
                return self._failed(log_lines, started)

            log_lines.append(self._container_logs(container))
            platforms, digests, error = self._parse_build_metadata(
                log_lines[-1], manifest.images, native
            )
            if error is not None:
                log_lines.append(f"[build] platform verification failed: {error}")
                return self._failed(log_lines, started)
            emulated = sorted(
                {platform for platform in platforms.values() if platform != native}
            )
            if emulated and not helper_needed:
                log_lines.append(
                    "[build] platform verification failed: emulated images were "
                    "produced without the QEMU helper image"
                )
                return self._failed(log_lines, started)

            repository, _, tag = image_tag.rpartition(":")
            log_lines.append(f"[build] committing {image_tag}")
            client.api.commit(container=container.id, repository=repository, tag=tag)

            # Confirm the commit produced a usable image before reporting success.
            committed = client.images.get(image_tag)

        except BuildHeadroomError as e:
            log_lines.append(f"[build] {e}")
            return self._failed(log_lines, started)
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
        image_digest = getattr(committed, "id", "") or ""
        resolved = {
            "format": "images",
            "entries": [f"{ref}@{digest}" for ref, digest in sorted(digests.items())],
        }
        log_lines.append(
            f"[build] committed {image_tag} in {duration:.1f}s ({size_bytes} bytes)"
        )
        log_lines.append(f"[build] image digest: {image_digest or 'unknown'}")
        return BuildResult(
            success=True,
            image_reference=image_tag,
            build_log="\n".join(line for line in log_lines if line),
            duration_seconds=duration,
            image_size_bytes=size_bytes,
            platforms=platforms,
            image_digests=digests,
            emulated_platforms=emulated,
            image_digest=image_digest,
            resolved_dependencies=resolved,
        )

    # ----------------------------------------------------------------- helpers

    @staticmethod
    def _host_platform(client) -> str:
        info = client.info() or {}
        return native_platform(
            architecture=info.get("Architecture"),
            os_type=info.get("OSType"),
        )

    @staticmethod
    def _registry_platforms(client, ref: str) -> list[str] | None:
        """Platforms advertised by an image manifest, or None for a single manifest.

        ``Platforms`` is absent for a registry image that is a single manifest
        rather than an index. Docker can still pull that image for any requested
        platform, so the build script's post-pull inspection is authoritative.
        """
        data = client.images.get_registry_data(ref)
        raw = (getattr(data, "attrs", None) or {}).get("Platforms") or []
        platforms = []
        for entry in raw:
            os_name = entry.get("os")
            architecture = entry.get("architecture")
            if not os_name or not architecture or architecture == "unknown":
                continue
            platform = normalize_platform(f"{os_name}/{architecture}")
            if platform not in platforms:
                platforms.append(platform)
        return platforms or None

    def _resolve_image_platforms(
        self,
        client,
        images: list[str],
        requested: str,
        native: str,
        overrides: dict[str, str] | None = None,
    ) -> tuple[list[tuple[str, str, list[str], list[str] | None]], str | None]:
        native = normalize_platform(native)
        requested = requested.strip().lower()
        overrides = overrides or {}
        allowed = allowed_platforms(native)
        specs: list[tuple[str, str, list[str], list[str] | None]] = []

        for ref in images:
            try:
                platforms = self._registry_platforms(client, ref)
            except DockerException as e:
                return [], f"could not inspect image {ref!r}: {e}"

            # A per-image pin outranks the manifest-wide setting for that image.
            # That is what lets one pipeline declare a native multi-arch image
            # and an amd64-only image without a pipeline-wide decision.
            pinned = overrides.get(ref)
            requested_for_image = pinned or requested
            candidates = candidate_platforms(native, requested_for_image)
            if platforms is not None:
                selected = next(
                    (candidate for candidate in candidates if candidate in platforms),
                    None,
                )
                if selected is None:
                    available = ", ".join(platforms)
                    if pinned:
                        return (
                            [],
                            f"image {ref!r} is pinned to {pinned} in ferry.yml, but "
                            f"the registry publishes: {available}.",
                        )
                    return (
                        [],
                        f"image {ref!r} has no platform in the allowed set "
                        f"({', '.join(allowed)}). Available platforms: {available}.",
                    )
            else:
                # Single-manifest images are opaque until pulled; use the first
                # preference and verify the actual architecture afterwards.
                selected = candidates[0]

            if selected not in allowed:
                if pinned:
                    return (
                        [],
                        f"image {ref!r} is pinned to {selected} in ferry.yml, which "
                        f"this host does not permit ({', '.join(allowed)}). Enable "
                        f"emulation (EXECUTION_EMULATION_ENABLED=true) or pin a "
                        f"platform the host can run.",
                    )
                return (
                    [],
                    f"image {ref!r} resolves to {selected}, which is not available "
                    f"under this host's platform policy ({', '.join(allowed)}).",
                )

            image_allowed = allowed if requested_for_image == "auto" else [selected]
            specs.append((ref, selected, image_allowed, platforms))

        return specs, None

    @staticmethod
    def _parse_build_metadata(
        log: str, images: list[str], native: str
    ) -> tuple[dict[str, str], dict[str, str], str | None]:
        platforms: dict[str, str] = {}
        digests: dict[str, str] = {}
        for line in log.splitlines():
            if line.startswith("FERRY_IMAGE_PLATFORM|"):
                _, ref, platform = line.split("|", 2)
                platforms[ref] = normalize_platform(platform)
            elif line.startswith("FERRY_IMAGE_DIGEST|"):
                _, ref, digest = line.split("|", 2)
                digests[ref] = digest
            elif line.startswith("FERRY_PLATFORM_UNVERIFIABLE|"):
                _, ref, requested = line.split("|", 2)
                return (
                    platforms,
                    digests,
                    f"could not verify the platform of {ref!r}: the registry "
                    f"publishes no platform list, and the daemon reported none "
                    f"after pulling {requested}. Pin the image by digest, or "
                    f"remove it from ferry.yml if it is not needed.",
                )

        missing = [ref for ref in images if ref not in platforms]
        if missing:
            return (
                platforms,
                digests,
                "missing resolved platform for: " + ", ".join(missing),
            )

        unsupported = [
            f"{ref}={platform}"
            for ref, platform in platforms.items()
            if platform not in allowed_platforms(native)
        ]
        if unsupported:
            return (
                platforms,
                digests,
                "image platform outside host policy: " + ", ".join(unsupported),
            )
        return platforms, digests, None

    def _check_platform_conflicts(
        self,
        bundle_path: Path,
        manifest,
        specs: list[tuple[str, str, list[str], list[str] | None]],
    ) -> tuple[str | None, str | None]:
        """Reject a pipeline platform directive that contradicts resolution.

        A pipeline that sets ``containerPlatform`` asks its inner daemon for
        that platform at execution time. If the build preloaded the image at a
        different platform, the task fails with a container error that says
        nothing about the cause. Rejecting at build time with both platforms
        named is the only place the researcher can still act on it.

        Returns ``(error, warning)``.
        """
        try:
            requested, dynamic = declared_platforms(bundle_path)
        except OSError:
            return None, None

        warning = None
        if dynamic and not requested:
            warning = (
                "[build] nextflow.config sets a container platform that could not "
                "be evaluated; it was not checked against the resolved images"
            )

        pinned = getattr(manifest, "platforms", {}) or {}
        for value in requested:
            wanted = normalize_platform(value)
            for ref, selected, _, _ in specs:
                if normalize_platform(selected) == wanted:
                    continue
                if ref in pinned:
                    detail = f"{ref} is pinned to {pinned[ref]} in ferry.yml"
                else:
                    detail = f"{ref} resolves to {selected} on this host"
                return (
                    f"nextflow.config sets a container platform of {wanted}, but "
                    f"{detail}. The task would ask its inner daemon for an image "
                    f"variant that was not preloaded. Remove the platform "
                    f"directive, or declare the image at {wanted} under "
                    f"'platforms:' in ferry.yml.",
                    warning,
                )
        return None, warning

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

    def _wait_for_marker(
        self, container, *, timeout: int, headroom_check: bool = True
    ) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            container.reload()
            if READY_MARKER in self._container_logs(container):
                return True
            if container.status not in ("created", "running"):
                return False
            if headroom_check:
                # The Sysbox build pulls images into its inner daemon; its
                # transient use is not bounded by the final image size.
                check_build_headroom()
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
