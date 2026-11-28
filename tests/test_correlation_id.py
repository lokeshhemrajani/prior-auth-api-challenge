from uuid import UUID

from fastapi.testclient import TestClient


def test_correlation_id_is_echoed(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Correlation-ID": "client-supplied-id"})

    assert response.headers["X-Correlation-ID"] == "client-supplied-id"


def test_correlation_id_is_generated(client: TestClient) -> None:
    response = client.get("/health")

    correlation_id = response.headers["X-Correlation-ID"]
    UUID(correlation_id)
