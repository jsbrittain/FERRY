#!/usr/bin/env python3
"""FERRY host scratch provisioner.

Runs on the platform host as a small root-owned Unix-socket service. It owns a
quota-enabled XFS scratch filesystem and allocates one project-quota directory
per execution request. The worker never needs host mount privileges.
"""

from __future__ import annotations

import argparse
import grp
import json
import logging
import os
import re
import shutil
import socketserver
import stat
import subprocess
import threading
from pathlib import Path

log = logging.getLogger("ferry-storage")

ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# Each job gets its own group so one job's scratch is not readable or writable
# by another. The gids are outside the range a distribution assigns to real
# accounts, and no /etc/group entry is needed: Docker accepts a numeric gid and
# the kernel only cares about the number.
GID_BASE = int(os.environ.get("FERRY_STORAGE_GID_BASE", "300000"))
SUBDIRS = ("work", "output", "docker")
# Group rwx, no access for others, and setgid so files created inside inherit
# the job's group rather than the container user's primary group.
DIR_MODE = 0o2770
# The workflow class runs root inside a Sysbox user namespace, where the job's
# gid is not mapped. `group_add` is rejected when the container starts, and the
# setgid bit cannot be represented either (`chmod: value too large` from the
# inner daemon). Its boundary is the user namespace, so its scratch is left
# world-accessible with the default group, as it was before per-job groups.
SHARED_DIR_MODE = 0o777


class Provisioner:
    def __init__(self, root: Path, max_mb: int, min_free_mb: int, state_path: Path):
        self.root = root
        self.max_mb = max_mb
        self.min_free_mb = min_free_mb
        self.state_path = state_path
        self.lock = threading.Lock()
        self.state = self._load_state()

    def _load_state(self) -> dict:
        if self.state_path.is_file():
            try:
                data = json.loads(self.state_path.read_text())
                if isinstance(data, dict):
                    data.setdefault("next_project_id", 1000)
                    data.setdefault("next_gid", GID_BASE)
                    data.setdefault("allocations", {})
                    return data
            except (OSError, ValueError):
                log.exception("could not read state; starting with an empty registry")
        return {"next_project_id": 1000, "next_gid": GID_BASE, "allocations": {}}

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, sort_keys=True))
        os.replace(tmp, self.state_path)

    def _xfs_quota(self, *commands: str) -> None:
        result = subprocess.run(
            [
                "xfs_quota",
                "-x",
                *sum((["-c", command] for command in commands), []),
                str(self.root),
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"xfs_quota failed: {result.stdout.strip()} {result.stderr.strip()}"
            )

    def _path(self, request_id: str) -> Path:
        return self.root / request_id

    def _next_gid(self) -> int:
        gid = int(self.state.get("next_gid", GID_BASE))
        self.state["next_gid"] = gid + 1
        return gid

    def _layout(self, path: Path) -> dict:
        """The directories the worker mounts. It cannot discover them itself:
        the allocation directory is group-only, and the worker is not in the
        job's group."""
        return {name: str(path / name) for name in SUBDIRS}

    def _prepare_layout(self, path: Path, gid: int, mode: int = DIR_MODE) -> None:
        """Create the job's mount points with its group and no world access.

        The worker mounts these; it must not create them, because the parent is
        owned by root with group-only access and the worker is not in the job's
        group.
        """
        os.chmod(path, mode)
        if mode != SHARED_DIR_MODE:
            os.chown(path, -1, gid)
        for name in SUBDIRS:
            directory = path / name
            directory.mkdir(parents=True, exist_ok=True)
            os.chmod(directory, mode)
            if mode != SHARED_DIR_MODE:
                os.chown(directory, -1, gid)

    def allocate(self, request_id: str, size_mb: int, shared: bool = False) -> dict:
        mode = SHARED_DIR_MODE if shared else DIR_MODE
        if not ID_RE.match(request_id):
            raise ValueError("invalid request id")
        if not 1 <= size_mb <= self.max_mb:
            raise ValueError(f"size_mb must be between 1 and {self.max_mb}")
        free_mb = shutil.disk_usage(self.root).free // (1024 * 1024)
        if size_mb + self.min_free_mb > free_mb:
            raise ValueError(
                f"insufficient scratch space: requested {size_mb} MB, "
                f"{free_mb} MB free, {self.min_free_mb} MB reserve"
            )

        with self.lock:
            existing = self.state["allocations"].get(request_id)
            if existing:
                path = Path(existing["path"])
                path.mkdir(parents=True, exist_ok=True)
                # Allocations created before per-job groups have no gid; give
                # them one rather than leaving them world-writable.
                gid = int(existing.get("gid") or 0) or self._next_gid()
                existing["gid"] = gid
                existing["shared"] = bool(existing.get("shared") or shared)
                self._prepare_layout(
                    path, gid, SHARED_DIR_MODE if existing["shared"] else DIR_MODE
                )
                self._xfs_quota(
                    f"limit -p bhard={size_mb}m {existing['project_id']}",
                )
                existing["size_mb"] = size_mb
                self._save_state()
                return {
                    "path": str(path),
                    "project_id": existing["project_id"],
                    "size_mb": size_mb,
                    "gid": gid,
                    "layout": self._layout(path),
                }

            project_id = int(self.state["next_project_id"])
            self.state["next_project_id"] = project_id + 1
            gid = self._next_gid()
            path = self._path(request_id)
            path.mkdir(parents=True, exist_ok=True)
            self._prepare_layout(path, gid, mode)
            try:
                self._xfs_quota(
                    f"project -s -p {path} {project_id}",
                    f"limit -p bhard={size_mb}m {project_id}",
                )
            except Exception:
                shutil.rmtree(path, ignore_errors=True)
                self.state["next_project_id"] = project_id
                raise

            self.state["allocations"][request_id] = {
                "path": str(path),
                "project_id": project_id,
                "size_mb": size_mb,
                "gid": gid,
            }
            self._save_state()
            return {
                "path": str(path),
                "project_id": project_id,
                "size_mb": size_mb,
                "gid": gid,
                "layout": self._layout(path),
            }

    def release(self, request_id: str) -> None:
        with self.lock:
            existing = self.state["allocations"].pop(request_id, None)
            if existing is None:
                return
            path = Path(existing["path"])
            try:
                self._xfs_quota(f"project -C -p {path}")
            finally:
                shutil.rmtree(path, ignore_errors=True)
                self._save_state()

    def list_allocations(self) -> list[dict]:
        with self.lock:
            return [
                {"id": request_id, **details}
                for request_id, details in sorted(self.state["allocations"].items())
            ]

    def status(self) -> dict:
        usage = shutil.disk_usage(self.root)
        return {
            "free_bytes": usage.free,
            "total_bytes": usage.total,
            "max_mb": self.max_mb,
            "min_free_mb": self.min_free_mb,
            "allocations": len(self.state["allocations"]),
        }


def _parse_command(raw: bytes) -> dict:
    try:
        payload = json.loads(raw.decode())
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"invalid JSON request: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("request must be a JSON object")
    return payload


class Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        provisioner: Provisioner = self.server.provisioner  # type: ignore[attr-defined]
        try:
            raw = self.rfile.readline(1024 * 1024)
            request = _parse_command(raw)
            op = request.get("op")
            if op == "allocate":
                response = {
                    "ok": True,
                    **provisioner.allocate(
                str(request["id"]),
                int(request["size_mb"]),
                bool(request.get("shared", False)),
            ),
                }
            elif op == "release":
                provisioner.release(str(request["id"]))
                response = {"ok": True}
            elif op == "status":
                response = {"ok": True, **provisioner.status()}
            elif op == "list":
                response = {"ok": True, "allocations": provisioner.list_allocations()}
            else:
                raise ValueError(f"unknown operation: {op!r}")
        except Exception as exc:
            log.warning("request failed: %s", exc)
            response = {"ok": False, "error": str(exc)}

        self.wfile.write((json.dumps(response) + "\n").encode())


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


def _socket_gid() -> int:
    # The worker is a member of the Docker group; using that group keeps the
    # socket reachable without exposing it to every host user.
    for name in ("docker", "ferry"):
        try:
            return grp.getgrnam(name).gr_gid
        except KeyError:
            continue
    return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="/var/lib/ferry/scratch")
    parser.add_argument("--socket", default="/run/ferry/storage.sock")
    parser.add_argument(
        "--max-mb",
        type=int,
        default=int(os.environ.get("FERRY_STORAGE_MAX_MB", "40960")),
    )
    parser.add_argument(
        "--min-free-mb",
        type=int,
        default=int(os.environ.get("FERRY_STORAGE_MIN_FREE_MB", "5120")),
    )
    parser.add_argument("--state", default="")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    state = Path(args.state) if args.state else root / ".ferry-storage-state.json"
    provisioner = Provisioner(root, args.max_mb, args.min_free_mb, state)

    socket_path = Path(args.socket)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        socket_path.unlink()
    except FileNotFoundError:
        pass

    server = Server(str(socket_path), Handler)
    server.provisioner = provisioner  # type: ignore[attr-defined]
    os.chmod(socket_path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IWGRP)
    try:
        os.chown(socket_path, 0, _socket_gid())
    except PermissionError:
        pass
    log.info("scratch provisioner listening on %s (root=%s)", socket_path, root)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        try:
            socket_path.unlink()
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    main()
