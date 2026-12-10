import json
import shutil
import socketserver
import tempfile
import threading
from pathlib import Path

import pytest

from app.services.scratch_service import ScratchClient, ScratchError


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        request = json.loads(self.rfile.readline().decode())
        if request["op"] == "allocate":
            response = {
                "ok": True,
                "path": f"/scratch/{request['id']}",
                "project_id": 7,
                "size_mb": request["size_mb"],
                "gid": 300007,
            }
        elif request["op"] == "release":
            response = {"ok": True}
        elif request["op"] == "status":
            response = {"ok": True, "free_bytes": 1024}
        elif request["op"] == "list":
            response = {"ok": True, "allocations": [{"id": "request-1"}]}
        elif request["op"] == "fail":
            response = {"ok": False, "error": "boom"}
        else:
            response = {"ok": False, "error": "unknown"}
        self.wfile.write((json.dumps(response) + "\n").encode())


@pytest.fixture
def socket_path():
    # AF_UNIX path limits are short on macOS; use a short temporary path.
    directory = tempfile.mkdtemp(prefix="ferry-scratch-", dir="/tmp")
    path = Path(directory) / "s.sock"

    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    server = Server(str(path), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield path
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        shutil.rmtree(directory, ignore_errors=True)


def test_allocate_release_and_status(socket_path):
    client = ScratchClient(socket_path=str(socket_path))

    allocation = client.allocate("request-1", 128)
    assert allocation.path == Path("/scratch/request-1")
    assert allocation.gid == 300007
    client.release("request-1")
    assert client.status()["free_bytes"] == 1024
    assert client.list_allocations() == [{"id": "request-1"}]


def test_provisioner_error_is_reported(socket_path):
    client = ScratchClient(socket_path=str(socket_path))

    with pytest.raises(ScratchError, match="boom"):
        client._request({"op": "fail"})


def test_missing_socket_is_reported(tmp_path):
    client = ScratchClient(socket_path=str(tmp_path / "missing.sock"))

    with pytest.raises(ScratchError, match="unavailable"):
        client.status()
