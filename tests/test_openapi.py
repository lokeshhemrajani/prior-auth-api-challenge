from fastapi.testclient import TestClient


def test_openapi_is_available(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "prior-auth-api"
    assert "/health" in schema["paths"]
    assert "/ready" in schema["paths"]
    assert "/v1/me" in schema["paths"]
    assert "/v1/dev/users" in schema["paths"]
    assert "/v1/requests" in schema["paths"]
    assert "/v1/me/requests" in schema["paths"]
    assert "/v1/practice/requests" in schema["paths"]
    assert "ProblemDetail" in schema["components"]["schemas"]
    assert "FieldError" in schema["components"]["schemas"]
    assert "HTTPBearer" in schema["components"]["securitySchemes"]
