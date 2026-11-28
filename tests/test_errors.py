from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.errors import register_exception_handlers
from app.middleware import CorrelationIdMiddleware


def test_not_found_uses_problem_detail(client: TestClient) -> None:
    response = client.get("/does-not-exist")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["title"] == "Not Found"
    assert body["code"] == "not_found"
    assert body["correlation_id"]


def test_validation_error_lists_fields() -> None:
    test_app = FastAPI()
    test_app.add_middleware(CorrelationIdMiddleware)
    register_exception_handlers(test_app)

    @test_app.get("/validate")
    def validate(x: int) -> dict[str, int]:
        return {"x": x}

    with TestClient(test_app) as client:
        response = client.get("/validate?x=not-an-integer")

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["errors"][0]["field"] == "query.x"
    assert body["errors"][0]["message"]
    assert body["correlation_id"]


def test_unhandled_error_is_redacted() -> None:
    test_app = FastAPI()
    test_app.add_middleware(CorrelationIdMiddleware)
    register_exception_handlers(test_app)

    @test_app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    with TestClient(test_app, raise_server_exceptions=False) as client:
        response = client.get("/boom")

    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error"
    assert body["detail"] == "An unexpected error occurred."
    assert "secret internal detail" not in response.text
