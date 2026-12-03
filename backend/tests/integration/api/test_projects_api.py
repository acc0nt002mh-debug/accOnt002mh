from __future__ import annotations

import json
import re
from typing import Any

from fastapi.testclient import TestClient

from app.storage.sqlite import Database

WRITE_HEADERS = {
    "Origin": "http://localhost:5173",
    "X-XADB-Client": "web",
}
_ULID = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")


def _post_project(client: TestClient, name: str, **extra: Any):
    return client.post(
        "/api/v1/projects",
        headers=WRITE_HEADERS,
        json={"name": name, **extra},
    )


def test_create_project_returns_contract_and_appends_one_audit_event(api_context) -> None:
    app, client = api_context

    response = _post_project(client, "  Alpha  ", description="first")

    assert response.status_code == 201
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["X-API-Version"] == "1"
    assert response.headers["X-Request-ID"]
    body = response.json()
    assert _ULID.fullmatch(body["id"])
    assert body["name"] == "Alpha"
    assert body["description"] == "first"
    assert body["status"] == "active"
    assert body["counts"] == {"sources": 0, "datasets": 0, "valid_versions": 0}
    assert "Idempotent-Replay" not in response.headers

    database: Database = app.state.database
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 1
        row = connection.execute("SELECT action, object_id FROM audit_events").fetchone()
        assert (row["action"], row["object_id"]) == ("project.created", body["id"])
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 0


def test_create_project_name_error_is_problem_json_without_echoing_input(
    api_context,
) -> None:
    _app, client = api_context
    secret = "invalid-name-\x01-private"

    response = _post_project(client, secret)

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["X-API-Version"] == "1"
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert secret not in response.text


def test_create_duplicate_active_name_maps_to_project_name_taken(api_context) -> None:
    _app, client = api_context
    assert _post_project(client, "Alpha").status_code == 201

    response = _post_project(client, "alpha")

    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "PROJECT_NAME_TAKEN"


def test_project_list_default_status_and_pagination(api_context) -> None:
    _app, client = api_context
    created = [_post_project(client, f"Project {index}").json() for index in range(4)]

    first = client.get("/api/v1/projects?limit=2")
    assert first.status_code == 200
    assert first.headers["X-API-Version"] == "1"
    first_body = first.json()
    assert first_body["limit"] == 2
    assert len(first_body["items"]) == 2
    assert first_body["next_cursor"]

    second = client.get(
        "/api/v1/projects",
        params={"limit": 2, "cursor": first_body["next_cursor"]},
    )
    assert second.status_code == 200
    all_ids = [item["id"] for item in first_body["items"] + second.json()["items"]]
    assert set(all_ids) == {item["id"] for item in created}
    assert len(all_ids) == len(set(all_ids)) == 4


def test_project_list_rejects_comma_and_repeated_sorts(api_context) -> None:
    _app, client = api_context

    comma = client.get(
        "/api/v1/projects",
        params={"sort": "created_at:asc,updated_at:desc"},
    )
    repeated = client.get(
        "/api/v1/projects",
        params=[("sort", "created_at:asc"), ("sort", "updated_at:desc")],
    )

    for response in (comma, repeated):
        assert response.status_code == 422
        assert response.headers["content-type"].startswith("application/problem+json")
        assert response.json()["code"] == "SORT_NOT_ALLOWED"


def test_project_list_sort_errors_follow_the_authoritative_code_mapping(api_context) -> None:
    _app, client = api_context

    unsupported_field = client.get("/api/v1/projects?sort=unknown:asc")
    unsupported_direction = client.get("/api/v1/projects?sort=name:sideways")
    malformed = client.get("/api/v1/projects?sort=name")

    assert unsupported_field.status_code == 422
    assert unsupported_field.json()["code"] == "VALIDATION_ERROR"
    assert unsupported_direction.status_code == 422
    assert unsupported_direction.json()["code"] == "VALIDATION_ERROR"
    assert malformed.status_code == 422
    assert malformed.json()["code"] == "VALIDATION_ERROR"


def test_project_list_invalid_cursor_is_safe_problem_json(api_context) -> None:
    _app, client = api_context
    cursor = "private-invalid-cursor"

    response = client.get("/api/v1/projects", params={"cursor": cursor})

    assert response.status_code == 400
    assert response.json()["code"] == "CURSOR_INVALID"
    assert cursor not in response.text


def test_project_list_fixed_id_ascending_tie_breaker_in_both_directions(
    api_context,
) -> None:
    app, client = api_context
    created = [_post_project(client, f"Tie {index}").json() for index in range(4)]
    project_ids = sorted(item["id"] for item in created)
    database: Database = app.state.database
    with database.unit_of_work() as connection:
        connection.execute(
            "UPDATE projects SET created_at = ? WHERE status = 'active'",
            ("2026-12-03T00:00:00.000000Z",),
        )

    descending = client.get("/api/v1/projects", params={"sort": "created_at:desc"})
    ascending = client.get("/api/v1/projects", params={"sort": "created_at:asc"})

    assert [item["id"] for item in descending.json()["items"]] == project_ids
    assert [item["id"] for item in ascending.json()["items"]] == project_ids


def test_project_read_routes_are_side_effect_free_and_archived_reads_are_allowed(
    api_context,
) -> None:
    app, client = api_context
    created = _post_project(client, "Archived").json()
    archive = client.patch(
        f"/api/v1/projects/{created['id']}",
        headers=WRITE_HEADERS,
        json={"status": "archived"},
    )
    assert archive.status_code == 200
    database: Database = app.state.database
    with database.connection() as connection:
        before = connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]

    detail = client.get(f"/api/v1/projects/{created['id']}")
    listed = client.get("/api/v1/projects", params={"status": "archived"})
    workflow = client.get(f"/api/v1/projects/{created['id']}/workflow")

    assert detail.status_code == 200
    assert detail.json()["status"] == "archived"
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [created["id"]]
    assert workflow.status_code == 200
    with database.connection() as connection:
        after = connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
    assert before == after


def test_every_get_endpoint_is_read_only(api_context) -> None:
    app, client = api_context
    created = _post_project(client, "All GET routes").json()
    database: Database = app.state.database

    def snapshot() -> tuple[list[tuple[Any, ...]], ...]:
        with database.connection() as connection:
            return tuple(
                [tuple(row) for row in connection.execute(query).fetchall()]
                for query in (
                    "SELECT * FROM projects ORDER BY id",
                    "SELECT * FROM audit_events ORDER BY seq",
                    'SELECT * FROM idempotency_records ORDER BY "key", method, path',
                )
            )

    before = snapshot()
    responses = [
        client.get("/api/v1/health"),
        client.get("/api/v1/system/info"),
        client.get("/api/v1/projects"),
        client.get(f"/api/v1/projects/{created['id']}"),
        client.get(f"/api/v1/projects/{created['id']}/workflow"),
    ]

    assert [response.status_code for response in responses] == [200] * 5
    assert snapshot() == before


def test_missing_project_returns_typed_not_found(api_context) -> None:
    _app, client = api_context

    response = client.get("/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAV")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "PROJECT_NOT_FOUND"


def test_project_write_routes_keep_local_request_guard(api_context) -> None:
    _app, client = api_context

    missing_origin = client.post("/api/v1/projects", json={"name": "Alpha"})
    missing_client_header = client.patch(
        "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAV",
        headers={"Origin": "http://localhost:5173"},
        json={"description": "x"},
    )
    cross_site_get = client.get(
        "/api/v1/projects",
        headers={"Sec-Fetch-Site": "cross-site"},
    )

    assert missing_origin.status_code == 403
    assert missing_origin.json()["code"] == "ORIGIN_NOT_ALLOWED"
    assert missing_client_header.status_code == 403
    assert missing_client_header.json()["code"] == "CSRF_HEADER_MISSING"
    assert cross_site_get.status_code == 403
    assert cross_site_get.json()["code"] == "ORIGIN_NOT_ALLOWED"


def test_duplicate_idempotency_key_headers_are_rejected(api_context) -> None:
    _app, client = api_context
    headers = [
        ("Origin", "http://localhost:5173"),
        ("X-XADB-Client", "web"),
        ("Content-Type", "application/json"),
        ("Idempotency-Key", "one"),
        ("Idempotency-Key", "two"),
    ]

    response = client.post(
        "/api/v1/projects",
        headers=headers,
        content=json.dumps({"name": "Duplicate header"}),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert "DUPLICATE_HEADER" in {error["code"] for error in response.json()["errors"]}
    database: Database = _app.state.database
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 0
