from fastapi import FastAPI


def test_all_system_get_routes_are_explicitly_read_only(app: FastAPI) -> None:
    paths = app.openapi()["paths"]
    assert set(paths) == {
        "/api/v1/health",
        "/api/v1/system/info",
        "/api/v1/projects",
        "/api/v1/projects/{pid}",
        "/api/v1/projects/{pid}/workflow",
    }

    get_operations = [
        operation
        for path_item in paths.values()
        for method, operation in path_item.items()
        if method.lower() == "get"
    ]
    assert len(get_operations) == 5
    assert all(operation.get("x-xadb-read-only") is True for operation in get_operations)
