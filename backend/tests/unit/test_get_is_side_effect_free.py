from fastapi import FastAPI


def test_all_get_routes_are_explicitly_read_only(app: FastAPI) -> None:
    paths = app.openapi()["paths"]
    assert set(paths) == {
        "/api/v1/health",
        "/api/v1/system/info",
        "/api/v1/projects",
        "/api/v1/projects/{pid}",
        "/api/v1/projects/{pid}/workflow",
        "/api/v1/projects/{pid}/sources",
        "/api/v1/projects/{pid}/sources/import-path",
        "/api/v1/projects/{pid}/sources/{sid}",
        "/api/v1/projects/{pid}/sources/{sid}/conversions",
        "/api/v1/projects/{pid}/datasets/{did}/sources/{sid}/conversions",
        "/api/v1/projects/{pid}/jobs",
        "/api/v1/projects/{pid}/jobs/{jid}",
        "/api/v1/projects/{pid}/jobs/{jid}/cancel",
        "/api/v1/projects/{pid}/jobs/{jid}/events",
        "/api/v1/projects/{pid}/datasets",
        "/api/v1/projects/{pid}/datasets/{did}",
        "/api/v1/projects/{pid}/datasets/{did}/versions",
        "/api/v1/projects/{pid}/datasets/{did}/versions/{vid}",
        "/api/v1/projects/{pid}/datasets/{did}/versions/{vid}/workflow",
        "/api/v1/projects/{pid}/datasets/{did}/versions/{vid}/deletion-preview",
        "/api/v1/projects/{pid}/datasets/{did}/versions/{vid}/deletion-operation",
        "/api/v1/projects/{pid}/deletion-operations/{operation_id}",
        "/api/v1/projects/{pid}/deletion-operations/{operation_id}/events",
        "/api/v1/projects/{pid}/deletion-operations/{operation_id}/confirm",
        "/api/v1/projects/{pid}/deletion-operations/{operation_id}/retry",
        "/api/v1/projects/{pid}/upload-sessions",
        "/api/v1/projects/{pid}/upload-sessions/{uid}",
        "/api/v1/projects/{pid}/upload-sessions/{uid}/chunks/{index}",
        "/api/v1/projects/{pid}/upload-sessions/{uid}/finalize",
        "/api/v1/projects/{pid}/upload-sessions/{uid}/cancel",
        "/api/v1/projects/{pid}/datasets/{did}/versions/{vid}/plans",
    }

    get_operations = [
        operation
        for path_item in paths.values()
        for method, operation in path_item.items()
        if method.lower() == "get"
    ]
    assert len(get_operations) == 19
    assert all(operation.get("x-xadb-read-only") is True for operation in get_operations)
