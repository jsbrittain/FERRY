from app.services.output_policy_service import POLICY_VERSION


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"
    assert data["redis"] == "connected"
    assert data["storage"] in ("ok", "low")
    assert data["free_disk_gb"] >= 0


def test_health_endpoint_response_shape(client):
    response = client.get("/api/health")
    data = response.json()
    assert set(data.keys()) == {
        "status",
        "database",
        "redis",
        "storage",
        "free_disk_gb",
    }
    assert data["status"] in ("ok", "degraded")
    assert data["database"] in ("connected", "disconnected")
    assert data["redis"] in ("connected", "disconnected")


def test_health_reports_degraded_storage(client, monkeypatch):
    from app.api.routes import health
    from app.core.storage import DiskStatus

    monkeypatch.setattr(
        health,
        "disk_status",
        lambda: DiskStatus(
            path="/outputs",
            free_gb=1.2,
            minimum_gb=5,
            ok=False,
        ),
    )

    response = client.get("/api/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    assert data["storage"] == "low"
    assert data["free_disk_gb"] == 1.2


def test_release_policy_requires_auth(anon_client):
    assert anon_client.get("/api/release-policy").status_code == 401


def test_release_policy_summary(client):
    response = client.get("/api/release-policy")

    assert response.status_code == 200
    data = response.json()
    assert data["version"] == POLICY_VERSION
    assert any(check["result"] == "block" for check in data["checks"])
    assert any(check["result"] == "flag" for check in data["checks"])


def test_platform_defaults(client):
    response = client.get("/api/platform-defaults")

    assert response.status_code == 200
    data = response.json()
    assert data["execution_disk_limit_mb"] > 0
    assert data["max_execution_disk_mb"] >= data["execution_disk_limit_mb"]
