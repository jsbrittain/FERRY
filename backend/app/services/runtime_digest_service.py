"""Record the content digest of each execution environment's runtime image.

The build cache key mixes in the environment's runtime identity, which includes
this digest. Without it, the identity is only the image *tag* — and the
deployment rebuilds runtime images under an unchanged tag whenever their build
context changes. A cached execution image built from the previous runtime would
then be reused silently.

The worker records the digest because it is the component with both the Docker
socket and the database.
"""

from __future__ import annotations

import logging

from docker.errors import DockerException, ImageNotFound
from sqlalchemy.orm import Session

from app.models.execution_environment import ExecutionEnvironment

logger = logging.getLogger("services.runtime_digest")


def refresh_runtime_digests(db: Session, client=None) -> dict[str, str]:
    """Store each environment's current image ID as its runtime digest.

    Returns the environments whose digest changed, keyed by identifier. An
    environment whose image is not present locally is left alone: it may be
    pulled on first use, and clearing the digest would make the cache key flap.
    """
    if client is None:
        import docker

        try:
            client = docker.from_env(timeout=30)
        except DockerException as exc:
            logger.warning("cannot reach Docker to record runtime digests: %s", exc)
            return {}

    updated: dict[str, str] = {}
    for env in db.query(ExecutionEnvironment).all():
        reference = (env.image_reference or "").strip()
        if not reference:
            continue
        try:
            image = client.images.get(reference)
        except ImageNotFound:
            logger.debug("runtime image %s is not present locally", reference)
            continue
        except DockerException as exc:
            logger.warning("cannot inspect runtime image %s: %s", reference, exc)
            continue

        digest = getattr(image, "id", "") or ""
        if not digest or digest == env.runtime_digest:
            continue
        env.runtime_digest = digest
        updated[env.identifier] = digest

    if updated:
        db.commit()
        logger.info(
            "Recorded runtime digests: %s",
            ", ".join(
                f"{name}={digest[:19]}…" for name, digest in sorted(updated.items())
            ),
        )
    return updated
