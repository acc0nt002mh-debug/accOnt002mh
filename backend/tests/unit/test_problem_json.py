import logging
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import DomainError
from app.main import create_app


class ValidationPayload(BaseModel):
    count: int


def _client_for(app: FastAPI) -> TestClient:
    return TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    )


def _assert_problem(response: Any, status_code: int, code: str) -> dict[str, Any]:
    assert response.status_code == status_code
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    expected = {
        "type",
        "title",
        "status",
        "code",
        "detail",
        "instance",
        "request_id",
        "retryable",
    }
    assert expected.issubset(body)
    assert body["status"] == status_code
    assert body["code"] == code
    assert body["request_id"] == response.headers["X-Request-ID"]
    assert body["type"] == f"urn:xadb:error:{code}"
    return body


def test_http_exceptions_use_problem_json(settings_factory: Any) -> None:
    client = _client_for(create_app(settings_factory()))
    body = _assert_problem(client.get("/api/v1/missing"), 404, "NOT_FOUND")

    assert body["detail"] == "The requested resource was not found."
    assert "detail" not in body or body["detail"] != "Not Found"


def test_validation_errors_include_safe_structured_field_errors(
    settings_factory: Any,
) -> None:
    app = create_app(settings_factory())

    def validate_payload(payload: ValidationPayload) -> dict[str, int]:
        return {"count": payload.count}

    app.add_api_route("/api/v1/test-validation", validate_payload, methods=["POST"])
    client = _client_for(app)
    response = client.post(
        "/api/v1/test-validation",
        headers={
            "Origin": "http://localhost:5173",
            "X-XADB-Client": "web",
        },
        json={"count": "PRIVATE_DATA_VALUE"},
    )
    body = _assert_problem(response, 422, "VALIDATION_ERROR")

    assert body["detail"] == "One or more request fields are invalid."
    assert body["errors"]
    assert body["errors"][0]["loc"] == ["body", "count"]
    assert "PRIVATE_DATA_VALUE" not in response.text


def test_domain_errors_use_problem_json(settings_factory: Any) -> None:
    app = create_app(settings_factory())

    def raise_domain_error() -> None:
        raise DomainError(
            "CONFLICT_EXAMPLE",
            "The requested operation conflicts with current state.",
            status_code=409,
        )

    app.add_api_route("/api/v1/test-domain-error", raise_domain_error, methods=["GET"])
    response = _client_for(app).get("/api/v1/test-domain-error")
    body = _assert_problem(response, 409, "CONFLICT_EXAMPLE")

    assert body["detail"] == "The requested operation conflicts with current state."


def test_domain_error_context_contains_only_safe_ids_and_counts(
    settings_factory: Any,
) -> None:
    app = create_app(settings_factory())

    def raise_domain_error() -> None:
        raise DomainError(
            "BUSY_EXAMPLE",
            "The requested operation cannot proceed.",
            status_code=409,
            context={"existing_job_id": "00000000000000000000000001", "active_count": 2},
        )

    app.add_api_route("/api/v1/test-domain-context", raise_domain_error, methods=["GET"])
    response = _client_for(app).get("/api/v1/test-domain-context")

    assert response.status_code == 409
    assert response.json()["context"] == {
        "existing_job_id": "00000000000000000000000001",
        "active_count": 2,
    }


def test_domain_error_context_mutation_cannot_leak_a_path_through_handler(
    settings_factory: Any,
) -> None:
    app = create_app(settings_factory())
    sentinel = r"C:\private\F01_MUTATED_CONTEXT_PATH"

    def raise_mutated_error() -> None:
        error = DomainError(
            "CONFLICT_EXAMPLE",
            "The requested operation conflicts with current state.",
            status_code=409,
            context={"source_id": "safe-source-id"},
        )
        assert error.context is not None
        error.context["source_id"] = sentinel
        raise error

    app.add_api_route("/api/v1/test-mutated-domain-context", raise_mutated_error, methods=["GET"])
    response = _client_for(app).get("/api/v1/test-mutated-domain-context")

    body = _assert_problem(response, 409, "CONFLICT_EXAMPLE")
    assert sentinel not in response.text
    assert "C:\\private\\F01_MUTATED_CONTEXT_PATH" not in response.text
    assert "context" not in body


def test_domain_error_context_added_unsafe_entry_is_omitted_by_handler(
    settings_factory: Any,
) -> None:
    app = create_app(settings_factory())
    sentinel = r"C:\private\F01_ADDED_CONTEXT_PATH"

    def raise_mutated_error() -> None:
        error = DomainError(
            "CONFLICT_EXAMPLE",
            "The requested operation conflicts with current state.",
            status_code=409,
            context={"active_count": 2},
        )
        assert error.context is not None
        error.context["private_path"] = sentinel
        raise error

    app.add_api_route("/api/v1/test-added-domain-context", raise_mutated_error, methods=["GET"])
    response = _client_for(app).get("/api/v1/test-added-domain-context")

    body = _assert_problem(response, 409, "CONFLICT_EXAMPLE")
    assert sentinel not in response.text
    assert "private_path" not in response.text
    assert "context" not in body


def test_domain_error_rejects_paths_in_public_context() -> None:
    import pytest

    with pytest.raises(ValueError, match="IDs"):
        DomainError(
            "UNSAFE_CONTEXT",
            "Safe detail.",
            context={"file_id": r"C:\private\secret.csv"},
        )


def test_unhandled_errors_are_safe_and_logged_with_request_id(
    settings_factory: Any,
    caplog: Any,
) -> None:
    app = create_app(settings_factory())

    def crash() -> None:
        raise RuntimeError(r"C:\private\dataset.csv")

    app.add_api_route("/api/v1/test-crash", crash, methods=["GET"])
    client = _client_for(app)
    with caplog.at_level(logging.ERROR, logger="xagenticdb"):
        response = client.get("/api/v1/test-crash")

    body = _assert_problem(response, 500, "INTERNAL_ERROR")
    assert body["detail"] == "The backend encountered an internal error."
    assert "C:\\private\\dataset.csv" not in response.text
    assert "Traceback" not in response.text
    assert "request_id=" + body["request_id"] in caplog.text
    assert "RuntimeError" in caplog.text
    assert "C:\\private\\dataset.csv" not in caplog.text
