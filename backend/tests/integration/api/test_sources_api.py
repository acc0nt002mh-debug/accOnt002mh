from __future__ import annotations

import errno
import json
import os
import subprocess
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.core import paths as paths_module
from app.core.actors import Actor
from app.core.clock import utc_timestamp
from app.core.errors import DomainError
from app.core.ids import new_ulid
from app.ingestion import service as service_module
from app.ingestion.models import ImportPathIn
from app.ingestion.service import IdempotencyContext
from app.main import create_app
from app.projects.models import ProjectCreate

WRITE_HEADERS = {
    "Origin": "http://localhost:5173",
    "X-XADB-Client": "web",
}


@pytest.fixture
def source_context(
    tmp_path: Path, settings_factory: Any
) -> Iterator[tuple[FastAPI, TestClient, Path]]:
    import_root = tmp_path / "import-root"
    import_root.mkdir()
    settings: Settings = settings_factory(
        workspace_dir=tmp_path / "workspace",
        import_roots={"samples": str(import_root)},
    )
    app = create_app(settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    ) as client:
        yield app, client, import_root


def _create_project(client: TestClient, name: str = "Source project") -> str:
    response = client.post("/api/v1/projects", headers=WRITE_HEADERS, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _upload(client: TestClient, project_id: str, name: str, body: bytes):
    return client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=WRITE_HEADERS,
        files={"file": (name, body, "text/csv")},
    )


def _table_count(app: FastAPI, table: str) -> int:
    assert table in {"source_files", "audit_events", "idempotency_records"}
    with app.state.database.connection() as connection:
        row = connection.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()
        return int(row["count"])


def test_upload_list_get_and_project_workflow_use_persisted_source(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    app, client, _import_root = source_context
    project_id = _create_project(client)
    body = b"name,value\nAda,1\n"

    uploaded = _upload(client, project_id, "sales.csv", body)

    assert uploaded.status_code == 201, uploaded.text
    source = uploaded.json()
    assert source["project_id"] == project_id
    assert source["original_name"] == "sales.csv"
    assert source["size_bytes"] == len(body)
    assert source["status"] == "stored"
    assert source["detected_format"] == "csv"
    assert "stored_rel_path" not in source

    listed = client.get(f"/api/v1/projects/{project_id}/sources")
    fetched = client.get(f"/api/v1/sources/{source['id']}")
    project = client.get(f"/api/v1/projects/{project_id}")
    workflow = client.get(f"/api/v1/projects/{project_id}/workflow")

    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [source["id"]]
    assert fetched.status_code == 200 and fetched.json() == source
    assert project.json()["counts"]["sources"] == 1
    intake = next(stage for stage in workflow.json()["stages"] if stage["stage"] == "intake")
    assert intake["status"] == "done"
    assert intake["detail_counts"] == {"sources": 1, "receiving": 0, "stored": 1, "failed": 0}

    with app.state.database.connection() as connection:
        row = connection.execute(
            "SELECT stored_rel_path, sha256 FROM source_files WHERE id = ?", (source["id"],)
        ).fetchone()
        assert row is not None
        stored = app.state.workspace.resolve_relative(row["stored_rel_path"])
        assert stored.read_bytes() == body
        assert row["sha256"] == source["sha256"]
        assert app.state.audit_service.verify_chain(connection).ok
    assert str(app.state.workspace.root) not in uploaded.text


def test_duplicate_upload_reuses_one_immutable_payload_and_records_duplicate(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    app, client, _import_root = source_context
    project_id = _create_project(client)
    body = b"id,value\n1,42\n"

    first = _upload(client, project_id, "first.csv", body).json()
    second_response = _upload(client, project_id, "renamed.csv", body)
    second = second_response.json()

    assert second_response.status_code == 201
    assert second["id"] != first["id"]
    assert second["duplicate_of"] == first["id"]
    with app.state.database.connection() as connection:
        row = connection.execute(
            "SELECT stored_rel_path FROM source_files WHERE id = ?", (second["id"],)
        ).fetchone()
        assert row is not None
        original = connection.execute(
            "SELECT stored_rel_path FROM source_files WHERE id = ?", (first["id"],)
        ).fetchone()
        assert original is not None
        assert row["stored_rel_path"] == original["stored_rel_path"]
    stored_files = [
        item
        for item in (app.state.workspace.project_dir(project_id) / "originals").rglob("*")
        if item.is_file()
    ]
    assert len(stored_files) == 1


def test_path_import_idempotency_replays_response_and_rejects_changed_request(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    app, client, import_root = source_context
    project_id = _create_project(client)
    (import_root / "a.csv").write_bytes(b"x,y\n1,2\n")
    (import_root / "b.csv").write_bytes(b"x,y\n3,4\n")
    headers = {**WRITE_HEADERS, "Idempotency-Key": "key-with-space is valid"}
    payload = {"root_id": "samples", "relative_path": "a.csv"}
    url = f"/api/v1/projects/{project_id}/sources/import-path"

    initial = client.post(url, headers=headers, json=payload)
    events_before_replay = _table_count(app, "audit_events")
    replay = client.post(url, headers=headers, json=payload)
    mismatch = client.post(
        url,
        headers=headers,
        json={"root_id": "samples", "relative_path": "b.csv"},
    )

    assert initial.status_code == 201
    assert initial.json()["id"] == replay.json()["id"]
    assert replay.headers["Idempotent-Replay"] == "true"
    assert replay.json() == initial.json()
    assert _table_count(app, "source_files") == 1
    assert _table_count(app, "audit_events") == events_before_replay
    assert mismatch.status_code == 422
    assert mismatch.json()["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_concurrent_same_key_path_imports_create_one_source_and_audit_pair(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    app, client, import_root = source_context
    project_id = _create_project(client)
    (import_root / "shared.csv").write_bytes(b"id\n1\n")
    path = f"/api/v1/projects/{project_id}/sources/import-path"
    request_body = {"root_id": "samples", "relative_path": "shared.csv"}
    command = ImportPathIn.model_validate(request_body)
    context = IdempotencyContext(
        key="same-key-concurrent",
        method="POST",
        path=path,
        request_body=request_body,
    )

    def import_once(_index: int):
        return app.state.source_service.import_from_path(
            project_id,
            command,
            Actor(),
            idempotency=context,
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(import_once, range(6)))

    source_ids = {
        result.source.id
        if result.source is not None
        else json.loads(result.response_body or "{}")["id"]
        for result in results
    }
    assert len(source_ids) == 1
    assert sum(result.replay for result in results) == 5
    assert _table_count(app, "source_files") == 1
    assert _table_count(app, "idempotency_records") == 1
    # One project-created event, plus the source intent and source-stored events.
    assert _table_count(app, "audit_events") == 3


def test_idempotency_failure_rolls_back_source_status_and_audit_then_recovers(
    tmp_path: Path, settings_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import_root = tmp_path / "import-root"
    import_root.mkdir()
    (import_root / "transaction.csv").write_bytes(b"a,b\n1,2\n")
    settings: Settings = settings_factory(
        workspace_dir=tmp_path / "workspace", import_roots={"samples": str(import_root)}
    )
    app = create_app(settings)
    path: str
    project_id: str
    headers = {**WRITE_HEADERS, "Idempotency-Key": "atomic-key"}
    payload = {"root_id": "samples", "relative_path": "transaction.csv"}

    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_id = _create_project(client)
        path = f"/api/v1/projects/{project_id}/sources/import-path"

        def fail_remember(*_args: Any, **_kwargs: Any):
            raise RuntimeError("simulated idempotency persistence failure")

        monkeypatch.setattr(app.state.source_service.idempotency_store, "remember", fail_remember)
        response = client.post(path, headers=headers, json=payload)
        assert response.status_code == 500
        assert _table_count(app, "source_files") == 1
        assert _table_count(app, "audit_events") == 2
        assert _table_count(app, "idempotency_records") == 0
        with app.state.database.connection() as connection:
            row = connection.execute("SELECT status FROM source_files").fetchone()
            assert row is not None and row["status"] == "receiving"
            assert app.state.audit_service.verify_chain(connection).ok

    recovered_app = create_app(settings)
    with TestClient(
        recovered_app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    ) as recovered_client:
        replay = recovered_client.post(path, headers=headers, json=payload)
        assert replay.status_code == 201
        assert replay.json()["status"] == "stored"
        assert _table_count(recovered_app, "source_files") == 1
        assert _table_count(recovered_app, "audit_events") == 3
        assert _table_count(recovered_app, "idempotency_records") == 1


@pytest.mark.parametrize("key", ["", "é", "a" * 129])
def test_path_import_rejects_invalid_idempotency_key(
    source_context: tuple[FastAPI, TestClient, Path], key: str
) -> None:
    _app, client, _import_root = source_context
    project_id = _create_project(client)
    url = f"/api/v1/projects/{project_id}/sources/import-path"
    if key == "é":
        headers = [
            *(
                (name.encode("ascii"), value.encode("ascii"))
                for name, value in WRITE_HEADERS.items()
            ),
            (b"Idempotency-Key", b"\xe9"),
        ]
        response = client.send(
            client.build_request(
                "POST",
                url,
                headers=headers,
                json={"root_id": "samples", "relative_path": "valid.csv"},
            )
        )
    else:
        response = client.post(
            url,
            headers={**WRITE_HEADERS, "Idempotency-Key": key},
            json={"root_id": "samples", "relative_path": "valid.csv"},
        )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_source_list_cursor_and_sort_validation(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    _app, client, _import_root = source_context
    project_id = _create_project(client)
    for name in ("c.csv", "a.csv", "b.csv"):
        response = _upload(client, project_id, name, f"v\n{name}\n".encode())
        assert response.status_code == 201

    url = f"/api/v1/projects/{project_id}/sources"
    first = client.get(url, params={"limit": 1, "sort": "original_name:asc"})
    second = client.get(
        url,
        params={
            "limit": 1,
            "sort": "original_name:asc",
            "cursor": first.json()["next_cursor"],
        },
    )
    repeated = client.get(url + "?sort=created_at:desc&sort=original_name:asc")
    comma_separated = client.get(url, params={"sort": "created_at:desc,original_name:asc"})
    bad_field = client.get(url, params={"sort": "unknown:asc"})
    bad_direction = client.get(url, params={"sort": "created_at:sideways"})

    assert [
        first.json()["items"][0]["original_name"],
        second.json()["items"][0]["original_name"],
    ] == [
        "a.csv",
        "b.csv",
    ]
    assert first.json()["next_cursor"]
    assert repeated.status_code == 422 and repeated.json()["code"] == "SORT_NOT_ALLOWED"
    assert (
        comma_separated.status_code == 422 and comma_separated.json()["code"] == "SORT_NOT_ALLOWED"
    )
    assert bad_field.status_code == 422 and bad_field.json()["code"] == "VALIDATION_ERROR"
    assert bad_direction.status_code == 422 and bad_direction.json()["code"] == "VALIDATION_ERROR"


def test_unsupported_and_oversized_uploads_leave_failed_attempts_only(
    tmp_path: Path, settings_factory: Any
) -> None:
    settings: Settings = settings_factory(workspace_dir=tmp_path / "workspace", max_upload_bytes=12)
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_id = _create_project(client)
        unsupported = _upload(client, project_id, "book.xlsx", b"not xlsx")
        oversized = _upload(client, project_id, "large.csv", b"a,b\n123456789\n")

        assert unsupported.status_code == 422
        assert unsupported.json()["code"] == "UNSUPPORTED_FORMAT"
        assert oversized.status_code == 413
        assert oversized.json()["code"] == "PAYLOAD_TOO_LARGE"
        assert _table_count(app, "source_files") == 2
        with app.state.database.connection() as connection:
            statuses = [row[0] for row in connection.execute("SELECT status FROM source_files")]
            assert statuses == ["failed", "failed"]
            assert app.state.audit_service.verify_chain(connection).ok
        intake = client.get(f"/api/v1/projects/{project_id}/workflow").json()["stages"][0]
        assert intake["status"] == "needs_attention"


def test_import_path_rejects_traversal_without_exposing_configured_paths(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    _app, client, import_root = source_context
    project_id = _create_project(client)
    secret_path = str(import_root)
    response = client.post(
        f"/api/v1/projects/{project_id}/sources/import-path",
        headers=WRITE_HEADERS,
        json={"root_id": "samples", "relative_path": "../outside.csv"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "PATH_NOT_ALLOWED"
    assert secret_path not in response.text


def _create_directory_link(link: Path, target: Path) -> bool:
    if os.name != "nt":
        try:
            link.symlink_to(target, target_is_directory=True)
            return True
        except OSError:
            return False
    escaped_link = str(link).replace("'", "''")
    escaped_target = str(target).replace("'", "''")
    command = (
        f"New-Item -ItemType Junction -Path '{escaped_link}' -Target '{escaped_target}' | Out-Null"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        check=False,
    )
    return result.returncode == 0 and link.exists()


def test_path_import_streams_the_exact_securely_opened_handle(
    source_context: tuple[FastAPI, TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _client, import_root = source_context
    project_id = app.state.project_service.create(ProjectCreate(name="Opened handle"), Actor()).id
    (import_root / "handle.csv").write_bytes(b"id\nopened\n")
    opened_descriptors: list[int] = []
    real_resolver = service_module.resolve_import_source
    real_copy = service_module.copy_stream_to_staging

    @contextmanager
    def capture_opened_handle(command: ImportPathIn, roots: Any, *, max_bytes: int):
        with real_resolver(command, roots, max_bytes=max_bytes) as opened:
            opened_descriptors.append(opened.stream.fileno())
            yield opened

    def assert_same_handle(source: BinaryIO, destination: Path, *, max_bytes: int):
        assert opened_descriptors
        assert source.fileno() == opened_descriptors[-1]
        return real_copy(source, destination, max_bytes=max_bytes)

    monkeypatch.setattr(service_module, "resolve_import_source", capture_opened_handle)
    monkeypatch.setattr(service_module, "copy_stream_to_staging", assert_same_handle)
    result = app.state.source_service.import_from_path(
        project_id,
        ImportPathIn(root_id="samples", relative_path="handle.csv"),
        Actor(),
    )

    assert result.source is not None and result.source.status == "stored"
    assert len(opened_descriptors) == 1


def test_path_import_race_never_reads_from_replaced_outside_path(
    source_context: tuple[FastAPI, TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _client, import_root = source_context
    project_id = app.state.project_service.create(ProjectCreate(name="Path race"), Actor()).id
    nested = import_root / "nested"
    nested.mkdir()
    (nested / "data.csv").write_bytes(b"id\ninside\n")
    outside = import_root.parent / "outside"
    outside.mkdir()
    external = outside / "data.csv"
    external.write_bytes(b"id\nsecret\n")
    backup = import_root / "nested-original"
    real_open = paths_module.os.open
    replaced = False

    def replace_path_before_open(
        path: str | os.PathLike[str],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        nonlocal replaced
        if not replaced:
            is_target_open = (
                os.name == "nt"
                and os.path.normcase(os.path.abspath(os.fspath(path)))
                == os.path.normcase(os.path.abspath(str(nested / "data.csv")))
            ) or (os.name != "nt" and dir_fd is not None and os.fspath(path) == "data.csv")
            if is_target_open:
                os.rename(nested, backup)
                if not _create_directory_link(nested, outside):
                    os.rename(backup, nested)
                    pytest.skip("The environment cannot create a directory symlink or junction.")
                replaced = True
        if dir_fd is None:
            return real_open(path, flags, mode)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(paths_module.os, "open", replace_path_before_open)
    try:
        result = app.state.source_service.import_from_path(
            project_id,
            ImportPathIn(root_id="samples", relative_path="nested/data.csv"),
            Actor(),
        )
        if os.name == "nt":
            pytest.fail("The opened Windows handle escaped the configured import root.")
        assert result.source is not None
        with app.state.database.connection() as connection:
            row = app.state.source_service.repository.get(connection, result.source.id)
            assert row is not None
            stored = app.state.workspace.resolve_relative(row["stored_rel_path"])
        assert stored.read_bytes() == b"id\ninside\n"
        assert stored.read_bytes() != external.read_bytes()
        assert replaced
    except DomainError as error:
        if os.name != "nt":
            raise
        assert error.code == "PATH_NOT_ALLOWED"
        assert external.read_bytes() == b"id\nsecret\n"
        assert _table_count(app, "source_files") == 0
        assert replaced
    finally:
        if replaced and (nested.is_symlink() or (os.name == "nt" and nested.exists())):
            if os.name == "nt" and not nested.is_symlink():
                os.rmdir(nested)
            else:
                nested.unlink(missing_ok=True)
        if replaced and backup.exists():
            os.rename(backup, nested)


def test_path_import_enforces_stream_limit_if_open_file_grows(
    source_context: tuple[FastAPI, TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client, import_root = source_context
    project_id = _create_project(client)
    source = import_root / "growing.csv"
    source.write_bytes(b"a,b\n")
    app.state.source_service.settings.sync_import_max_bytes = 8
    real_copy = service_module.copy_stream_to_staging

    def grow_then_copy(stream: BinaryIO, destination: Path, *, max_bytes: int):
        with source.open("ab") as writer:
            writer.write(b"123456")
        return real_copy(stream, destination, max_bytes=max_bytes)

    monkeypatch.setattr(service_module, "copy_stream_to_staging", grow_then_copy)
    response = client.post(
        f"/api/v1/projects/{project_id}/sources/import-path",
        headers=WRITE_HEADERS,
        json={"root_id": "samples", "relative_path": "growing.csv"},
    )

    assert response.status_code == 413
    assert response.json()["code"] == "PAYLOAD_TOO_LARGE"
    assert str(import_root) not in response.text


def test_archived_project_rejects_upload_and_path_import(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    _app, client, import_root = source_context
    project_id = _create_project(client)
    (import_root / "archived.csv").write_bytes(b"a,b\n1,2\n")
    archived = client.patch(
        f"/api/v1/projects/{project_id}",
        headers=WRITE_HEADERS,
        json={"status": "archived"},
    )
    upload = _upload(client, project_id, "blocked.csv", b"a,b\n1,2\n")
    imported = client.post(
        f"/api/v1/projects/{project_id}/sources/import-path",
        headers=WRITE_HEADERS,
        json={"root_id": "samples", "relative_path": "archived.csv"},
    )

    assert archived.status_code == 200
    assert upload.status_code == 409 and upload.json()["code"] == "PROJECT_ARCHIVED"
    assert imported.status_code == 409 and imported.json()["code"] == "PROJECT_ARCHIVED"
    with _app.state.database.connection() as connection:
        assert _app.state.source_service.repository.workflow_counts(connection, project_id) == {
            "sources": 0,
            "receiving": 0,
            "stored": 0,
            "failed": 0,
        }


def test_disk_full_is_reported_as_507_and_failure_is_audited(
    source_context: tuple[FastAPI, TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client, _import_root = source_context
    project_id = _create_project(client)

    def fail_with_disk_full(*_args: Any, **_kwargs: Any):
        raise OSError(errno.ENOSPC, "simulated full disk")

    monkeypatch.setattr("app.ingestion.service.copy_stream_to_staging", fail_with_disk_full)
    response = _upload(client, project_id, "full.csv", b"a,b\n1,2\n")

    assert response.status_code == 507
    assert response.json()["code"] == "DISK_SPACE_INSUFFICIENT"
    with app.state.database.connection() as connection:
        row = connection.execute("SELECT status FROM source_files").fetchone()
        assert row is not None and row["status"] == "failed"
        audit_rows = connection.execute(
            "SELECT details FROM audit_events WHERE action = 'source.failed'"
        ).fetchall()
        assert len(audit_rows) == 1
        assert app.state.audit_service.verify_chain(connection).ok
    assert "C:\\" not in response.text


def test_path_import_enforces_synchronous_size_limit_with_actionable_message(
    tmp_path: Path, settings_factory: Any
) -> None:
    import_root = tmp_path / "import-root"
    import_root.mkdir()
    (import_root / "too-large.csv").write_bytes(b"larger than limit")
    settings: Settings = settings_factory(
        workspace_dir=tmp_path / "workspace",
        import_roots={"samples": str(import_root)},
        sync_import_max_bytes=4,
    )
    app = create_app(settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    ) as client:
        project_id = _create_project(client)
        response = client.post(
            f"/api/v1/projects/{project_id}/sources/import-path",
            headers=WRITE_HEADERS,
            json={"root_id": "samples", "relative_path": "too-large.csv"},
        )

        assert response.status_code == 413
        assert response.json()["code"] == "PAYLOAD_TOO_LARGE"
        assert "use upload or raise" in response.json()["detail"].casefold()
        assert _table_count(app, "source_files") == 0


def test_startup_recovers_finalized_source_after_interrupted_database_commit(
    tmp_path: Path, settings_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings: Settings = settings_factory(workspace_dir=tmp_path / "workspace")
    app = create_app(settings)
    source_id: str | None = None
    project_id: str

    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_id = _create_project(client)

        def interrupted(*_args: Any, **_kwargs: Any):
            raise RuntimeError("simulated interruption after file finalization")

        monkeypatch.setattr(app.state.source_service, "_store_completed", interrupted)
        failed_response = _upload(client, project_id, "recover.csv", b"a,b\n1,2\n")
        assert failed_response.status_code == 500
        with app.state.database.connection() as connection:
            row = connection.execute(
                "SELECT id, status FROM source_files WHERE project_id = ?", (project_id,)
            ).fetchone()
            assert row is not None and row["status"] == "receiving"
            source_id = str(row["id"])
            assert (
                app.state.workspace.staging_dir(project_id, source_id)
                .joinpath("complete.json")
                .is_file()
            )

    recovered_app = create_app(settings)
    with TestClient(
        recovered_app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    ) as recovered_client:
        response = recovered_client.get(f"/api/v1/sources/{source_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "stored"
        with recovered_app.state.database.connection() as connection:
            assert app.state.audit_service.verify_chain(connection).ok


def test_startup_marks_unsealed_receiving_row_failed_and_cleans_only_its_staging(
    tmp_path: Path, settings_factory: Any
) -> None:
    settings: Settings = settings_factory(workspace_dir=tmp_path / "workspace")
    app = create_app(settings)
    source_id = new_ulid()

    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False):
        project = app.state.project_service.create(
            ProjectCreate(name="Recovery project"),
            Actor(),
        )
        project_id = project.id
        with app.state.database.unit_of_work() as connection:
            app.state.source_service.repository.insert_receiving(
                connection,
                source_id=source_id,
                project_id=project_id,
                original_name="lost.csv",
                imported_via="upload",
                created_at=utc_timestamp(app.state.source_service.clock.now()),
            )
            app.state.audit_service.append(
                connection,
                Actor(),
                "source.receive_started",
                "source_file",
                source_id,
                project_id=project_id,
                details={"source_id": source_id},
            )
        stage = app.state.workspace.staging_dir(project_id, source_id)
        stage.mkdir(parents=True)
        (stage / "payload").write_bytes(b"unsealed")
        other_stage = app.state.workspace.staging_dir(project_id, new_ulid())
        other_stage.mkdir(parents=True)
        (other_stage / "owner-data").write_text("leave alone", encoding="utf-8")

    recovered_app = create_app(settings)
    with TestClient(
        recovered_app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    ):
        with recovered_app.state.database.connection() as connection:
            row = connection.execute(
                "SELECT status FROM source_files WHERE id = ?", (source_id,)
            ).fetchone()
            assert row is not None and row["status"] == "failed"
            assert recovered_app.state.audit_service.verify_chain(connection).ok
        assert not stage.exists()
        assert (other_stage / "owner-data").read_text(encoding="utf-8") == "leave alone"
