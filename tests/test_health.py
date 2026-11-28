from collections.abc import Callable, Iterator
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_db
from app.main import app


class FakeSession:
    def execute(self, *args: Any, **kwargs: Any) -> None:
        return None


class BrokenSession:
    def execute(self, *args: Any, **kwargs: Any) -> None:
        raise SQLAlchemyError("database unavailable")


def _db_override(session: object) -> Callable[[], Iterator[object]]:
    def override() -> Iterator[object]:
        yield session

    return override


def test_health(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "prior-auth-api",
        "version": "0.1.0",
    }


def test_ready_when_database_is_reachable(client: TestClient) -> None:
    app.dependency_overrides[get_db] = _db_override(FakeSession())

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok"}


def test_ready_when_database_is_unreachable(client: TestClient) -> None:
    app.dependency_overrides[get_db] = _db_override(BrokenSession())

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["code"] == "service_unavailable"
    assert body["detail"] == "The database is not reachable."
    assert body["correlation_id"]
