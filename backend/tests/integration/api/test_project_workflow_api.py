from __future__ import annotations

WRITE_HEADERS = {
    "Origin": "http://localhost:5173",
    "X-XADB-Client": "web",
}


def test_workflow_for_existing_project_reports_placeholder_stages(api_context) -> None:
    _app, client = api_context
    created = client.post(
        "/api/v1/projects",
        headers=WRITE_HEADERS,
        json={"name": "Workflow"},
    ).json()

    response = client.get(f"/api/v1/projects/{created['id']}/workflow")

    assert response.status_code == 200
    body = response.json()
    assert [stage["stage"] for stage in body["stages"]] == [
        "intake",
        "canonical",
        "explore",
        "profile",
        "quality",
        "cleaning_proposal",
    ]
    assert {stage["status"] for stage in body["stages"]} == {"not_started"}
    assert body["next_stage"] == "intake"


def test_workflow_for_missing_project_returns_typed_not_found(api_context) -> None:
    _app, client = api_context

    response = client.get("/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAV/workflow")

    assert response.status_code == 404
    assert response.json()["code"] == "PROJECT_NOT_FOUND"
