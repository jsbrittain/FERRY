import os

import httpx

# Smoke tests run against a live deployment, so they are executed from the host
# that can reach it (see the `test-smoke` Make target), not from inside the
# backend container.
BASE_URL = (
    os.environ.get("FERRY_REACHABLE_URL")
    or os.environ.get("PUBLIC_URL")
    or "https://localhost"
).rstrip("/")


def test_health_endpoint_over_https():
    response = httpx.get(f"{BASE_URL}/api/health", verify=False, timeout=10)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"
