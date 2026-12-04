import json
import socket
from pathlib import Path

from app.core.config import settings


class ScratchError(RuntimeError):
    """Raised when the host scratch provisioner cannot satisfy a request."""


class ScratchClient:
    def __init__(self, socket_path: str | None = None, timeout: float = 30):
        self.socket_path = socket_path or settings.scratch_socket
        self.timeout = timeout

    def _request(self, payload: dict) -> dict:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(self.timeout)
                sock.connect(self.socket_path)
                sock.sendall((json.dumps(payload) + "\n").encode())
                raw = b""
                while not raw.endswith(b"\n"):
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
        except OSError as exc:
            raise ScratchError(
                f"scratch provisioner unavailable at {self.socket_path}: {exc}"
            ) from exc

        try:
            response = json.loads(raw.decode())
        except (UnicodeDecodeError, ValueError) as exc:
            raise ScratchError(f"invalid scratch provisioner response: {exc}") from exc
        if not response.get("ok"):
            raise ScratchError(response.get("error", "scratch operation failed"))
        return response

    def allocate(self, request_id: str, size_mb: int) -> Path:
        response = self._request(
            {"op": "allocate", "id": request_id, "size_mb": size_mb}
        )
        return Path(response["path"])

    def release(self, request_id: str) -> None:
        self._request({"op": "release", "id": request_id})

    def status(self) -> dict:
        return self._request({"op": "status"})

    def list_allocations(self) -> list[dict]:
        return self._request({"op": "list"})["allocations"]
