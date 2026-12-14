from __future__ import annotations

import errno
import hashlib
import io
import json
import logging
import os
import subprocess
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event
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
from app.ingestion.service import IdempotencyContext, _CompletedSource
from app.main import create_app
from app.projects.models import ProjectCreate, ProjectPatch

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


def test_archive_conflicts_while_source_is_receiving(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    app, client, _import_root = source_context
    project_id = _create_project(client)
    read_started = Event()
    release_read = Event()
    body = b"id,value\n1,synthetic\n"

    class ControlledStream:
        returned = False

        def read(self, _size: int = -1) -> bytes:
            if self.returned:
                return b""
            read_started.set()
            if not release_read.wait(timeout=5):
                raise TimeoutError("The test did not release its controlled upload stream.")
            self.returned = True
            return body

    with ThreadPoolExecutor(max_workers=1) as executor:
        upload = executor.submit(
            app.state.source_service.receive_upload,
            project_id,
            ControlledStream(),
            "in-flight.csv",
        )
        assert read_started.wait(timeout=5)
        archived = client.patch(
            f"/api/v1/projects/{project_id}",
            headers=WRITE_HEADERS,
            json={"status": "archived"},
        )
        release_read.set()
        source = upload.result(timeout=5)

    assert archived.status_code == 409
    assert archived.headers["content-type"].startswith("application/problem+json")
    assert archived.json()["code"] == "PROJECT_HAS_ACTIVE_JOBS"
    assert source.status == "stored"
    assert app.state.project_service.get(project_id).status == "active"
    with app.state.database.connection() as connection:
        assert (
            connection.execute(
                "SELECT status FROM source_files WHERE id = ?", (source.id,)
            ).fetchone()["status"]
            == "stored"
        )
        assert app.state.audit_service.verify_chain(connection).ok


def test_archive_conflicts_after_final_link_before_source_commit(
    source_context: tuple[FastAPI, TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, _client, _import_root = source_context
    project_id = _create_project(_client)
    source_service = app.state.source_service
    store_completed = source_service._store_completed
    blocked: list[str] = []

    def archive_between_finalize_and_store(manifest: _CompletedSource, actor: Actor):
        final_path = source_service._resolve_final_path(manifest)
        assert final_path.is_file()
        with app.state.database.connection() as connection:
            row = connection.execute(
                "SELECT status FROM source_files WHERE id = ?", (manifest.source_id,)
            ).fetchone()
            assert row is not None and row["status"] == "receiving"
        with pytest.raises(DomainError) as error:
            app.state.project_service.update(
                project_id,
                ProjectPatch(status="archived"),
                Actor(),
            )
        blocked.append(error.value.code)
        return store_completed(manifest, actor)

    monkeypatch.setattr(source_service, "_store_completed", archive_between_finalize_and_store)
    source = source_service.receive_upload(
        project_id,
        io.BytesIO(b"id,value\n1,synthetic\n"),
        "archive-window.csv",
    )

    assert blocked == ["PROJECT_HAS_ACTIVE_JOBS"]
    assert source.status == "stored"
    assert app.state.project_service.get(project_id).status == "active"
    with app.state.database.connection() as connection:
        assert app.state.audit_service.verify_chain(connection).ok


def test_archive_before_intake_rejects_without_creating_a_source_attempt(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    app, client, _import_root = source_context
    project_id = _create_project(client)
    response = client.patch(
        f"/api/v1/projects/{project_id}",
        headers=WRITE_HEADERS,
        json={"status": "archived"},
    )
    assert response.status_code == 200

    with pytest.raises(DomainError) as error:
        app.state.source_service.receive_upload(
            project_id,
            io.BytesIO(b"id,value\n1,synthetic\n"),
            "after-archive.csv",
        )

    assert error.value.code == "PROJECT_ARCHIVED"
    with app.state.database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM source_files").fetchone()[0] == 0
        assert app.state.audit_service.verify_chain(connection).ok


def test_finalization_failure_after_hard_link_cleans_unreferenced_artifact(
    source_context: tuple[FastAPI, TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, client, _import_root = source_context
    project_id = _create_project(client)
    payload = b"id,value\n1,synthetic\n"
    source_id = new_ulid()
    monkeypatch.setattr(app.state.source_service, "id_generator", lambda: source_id)
    finalize = service_module.StagedCommit.finalize

    def fail_after_link(commit: Any, final_path: Path) -> Path:
        result = finalize(commit, final_path)
        raise service_module.StagedCommitFinalizationError(result)

    monkeypatch.setattr(service_module.StagedCommit, "finalize", fail_after_link)
    response = _upload(client, project_id, "finalize-failure.csv", payload)

    digest = hashlib.sha256(payload).hexdigest()
    final_path = (
        app.state.workspace.originals_dir(project_id) / digest[:2] / digest / "finalize-failure.csv"
    )
    assert response.status_code == 500
    assert not final_path.exists()
    assert not app.state.workspace.staging_dir(project_id, source_id).exists()
    with app.state.database.connection() as connection:
        row = connection.execute(
            "SELECT status, stored_rel_path FROM source_files WHERE id = ?", (source_id,)
        ).fetchone()
        assert row is not None and row["status"] == "failed"
        assert row["stored_rel_path"] is None
        assert app.state.audit_service.verify_chain(connection).ok


def test_artifact_cleanup_failure_logs_no_path_and_preserves_unpublished_bytes(
    source_context: tuple[FastAPI, TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, client, _import_root = source_context
    project_id = _create_project(client)
    payload = b"id,value\n1,synthetic\n"
    source_id = new_ulid()
    sentinel = r"XADB_PRIVATE_SENTINEL_C:\Users\synthetic\secret.csv"
    monkeypatch.setattr(app.state.source_service, "id_generator", lambda: source_id)
    finalize = service_module.StagedCommit.finalize

    def fail_after_link(commit: Any, final_path: Path) -> Path:
        result = finalize(commit, final_path)
        raise service_module.StagedCommitFinalizationError(result)

    def fail_cleanup(path: Path) -> None:
        raise OSError(5, "XADB_PRIVATE_ARTIFACT_MESSAGE", sentinel)

    monkeypatch.setattr(service_module.StagedCommit, "finalize", fail_after_link)
    monkeypatch.setattr(service_module, "_remove_final_file", fail_cleanup)
    with caplog.at_level(logging.ERROR, logger="xagenticdb"):
        response = _upload(client, project_id, "artifact-cleanup-failure.csv", payload)

    digest = hashlib.sha256(payload).hexdigest()
    final_path = (
        app.state.workspace.originals_dir(project_id)
        / digest[:2]
        / digest
        / "artifact-cleanup-failure.csv"
    )
    assert response.status_code == 500
    assert sentinel not in response.text
    assert "XADB_PRIVATE_ARTIFACT_MESSAGE" not in response.text
    assert "XADB_PRIVATE_ARTIFACT_MESSAGE" not in caplog.text
    assert sentinel not in caplog.text
    assert all(sentinel not in record.getMessage() for record in caplog.records)
    captured_stderr = capsys.readouterr().err
    assert "XADB_PRIVATE_ARTIFACT_MESSAGE" not in captured_stderr
    assert sentinel not in captured_stderr
    assert final_path.read_bytes() == payload
    assert app.state.workspace.staging_dir(project_id, source_id).is_dir()
    with app.state.database.connection() as connection:
        row = connection.execute(
            "SELECT status, stored_rel_path FROM source_files WHERE id = ?", (source_id,)
        ).fetchone()
        assert row is not None and row["status"] == "failed"
        assert row["stored_rel_path"] is None
        assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0


def test_startup_retries_final_artifact_cleanup_after_transient_failure(
    source_context: tuple[FastAPI, TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, client, _import_root = source_context
    project_id = _create_project(client)
    payload = b"id,value\n1,synthetic\n"
    source_id = new_ulid()
    monkeypatch.setattr(app.state.source_service, "id_generator", lambda: source_id)
    finalize = service_module.StagedCommit.finalize
    remove_final_file = service_module._remove_final_file
    cleanup_attempts = 0

    def fail_after_link(commit: Any, final_path: Path) -> Path:
        result = finalize(commit, final_path)
        raise service_module.StagedCommitFinalizationError(result)

    def fail_cleanup_once(path: Path) -> None:
        nonlocal cleanup_attempts
        cleanup_attempts += 1
        if cleanup_attempts == 1:
            raise PermissionError("synthetic transient cleanup failure")
        remove_final_file(path)

    monkeypatch.setattr(service_module.StagedCommit, "finalize", fail_after_link)
    monkeypatch.setattr(service_module, "_remove_final_file", fail_cleanup_once)
    response = _upload(client, project_id, "cleanup-retry.csv", payload)

    digest = hashlib.sha256(payload).hexdigest()
    final_path = (
        app.state.workspace.originals_dir(project_id) / digest[:2] / digest / "cleanup-retry.csv"
    )
    stage_dir = app.state.workspace.staging_dir(project_id, source_id)
    assert response.status_code == 500
    assert cleanup_attempts == 1
    assert final_path.is_file()
    assert stage_dir.is_dir()

    monkeypatch.setattr(service_module, "_remove_final_file", remove_final_file)
    app.state.source_service.recover_interrupted()

    assert not final_path.exists()
    assert not stage_dir.exists()
    with app.state.database.connection() as connection:
        row = connection.execute(
            "SELECT status, stored_rel_path FROM source_files WHERE id = ?", (source_id,)
        ).fetchone()
        assert row is not None and row["status"] == "failed"
        assert row["stored_rel_path"] is None
        assert app.state.audit_service.verify_chain(connection).ok


def test_unreferenced_artifact_cleanup_preserves_a_path_used_by_duplicate_sources(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    app, client, _import_root = source_context
    project_id = _create_project(client)
    payload = b"id,value\n1,synthetic\n"
    first = _upload(client, project_id, "shared.csv", payload)
    second = _upload(client, project_id, "shared.csv", payload)
    assert first.status_code == second.status_code == 201

    with app.state.database.connection() as connection:
        rows = connection.execute(
            "SELECT * FROM source_files WHERE project_id = ? AND status = 'stored' ORDER BY id",
            (project_id,),
        ).fetchall()
        assert len(rows) == 2
        assert rows[0]["stored_rel_path"] == rows[1]["stored_rel_path"]
        source_row = rows[0]
        manifest = _CompletedSource(
            version=1,
            source_id=str(source_row["id"]),
            project_id=project_id,
            original_name=str(source_row["original_name"]),
            size_bytes=int(source_row["size_bytes"]),
            sha256=str(source_row["sha256"]),
            detected_format=source_row["detected_format"],
            imported_via=source_row["imported_via"],
            stored_rel_path=str(source_row["stored_rel_path"]),
        )
        assert app.state.audit_service.verify_chain(connection).ok

    stored_path = app.state.workspace.resolve_relative(manifest.stored_rel_path)
    original_bytes = stored_path.read_bytes()
    app.state.source_service._cleanup_unreferenced_final_artifact(manifest)
    assert stored_path.read_bytes() == original_bytes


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
    fetched = client.get(f"/api/v1/projects/{project_id}/sources/{source['id']}")
    project = client.get(f"/api/v1/projects/{project_id}")
    workflow = client.get(f"/api/v1/projects/{project_id}/workflow")

    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [source["id"]]
    assert fetched.status_code == 200 and fetched.json() == source
    assert project.json()["counts"]["sources"] == 1
    intake = next(stage for stage in workflow.json()["stages"] if stage["stage"] == "intake")
    assert intake["status"] == "done"
    assert intake["detail_counts"] == {
        "sources": 1,
        "receiving": 0,
        "stored": 1,
        "failed": 0,
        "cancelled": 0,
        "integrity_mismatch": 0,
    }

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


def test_project_scoped_source_detail_does_not_disclose_cross_project_metadata(
    source_context: tuple[FastAPI, TestClient, Path],
) -> None:
    app, client, _import_root = source_context
    project_a = _create_project(client, "Isolation Project A")
    project_b = _create_project(client, "Isolation Project B")
    payload = b"record,value\n1,synthetic\n"

    uploaded = _upload(client, project_a, "project-a-only.csv", payload)
    assert uploaded.status_code == 201
    source = uploaded.json()
    source_id = source["id"]

    listed_a = client.get(f"/api/v1/projects/{project_a}/sources")
    listed_b = client.get(f"/api/v1/projects/{project_b}/sources")
    detail_a = client.get(f"/api/v1/projects/{project_a}/sources/{source_id}")
    detail_b = client.get(f"/api/v1/projects/{project_b}/sources/{source_id}")
    detail_missing = client.get(f"/api/v1/projects/{project_a}/sources/{new_ulid()}")
    legacy_unscoped = client.get(f"/api/v1/sources/{source_id}")

    assert listed_a.status_code == listed_b.status_code == 200
    assert [item["id"] for item in listed_a.json()["items"]] == [source_id]
    assert listed_b.json()["items"] == []
    assert detail_a.status_code == 200 and detail_a.json() == source
    assert detail_b.status_code == detail_missing.status_code == 404
    assert detail_b.headers["content-type"].startswith("application/problem+json")
    for field in ("type", "title", "status", "code", "detail"):
        assert detail_b.json()[field] == detail_missing.json()[field]
    assert detail_b.json()["code"] == "SOURCE_NOT_FOUND"
    assert "project-a-only.csv" not in detail_b.text
    assert source["sha256"] not in detail_b.text
    assert legacy_unscoped.status_code == 404
    assert "project-a-only.csv" not in legacy_unscoped.text
    assert source["sha256"] not in legacy_unscoped.text

    with app.state.database.connection() as connection:
        row = connection.execute(
            "SELECT stored_rel_path FROM source_files WHERE id = ? AND project_id = ?",
            (source_id, project_a),
        ).fetchone()
    assert row is not None
    artifact = app.state.workspace.resolve_relative(row["stored_rel_path"])
    project_a_originals = app.state.workspace.originals_dir(project_a).resolve()
    project_b_dir = app.state.workspace.project_dir(project_b).resolve()
    assert artifact.is_file()
    assert artifact.is_relative_to(project_a_originals)
    assert not artifact.is_relative_to(project_b_dir)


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


@pytest.mark.parametrize(
    ("payload", "expected_status"),
    [
        (b"a,b\n1234,6\n", 201),
        (b"a,b\n12345,6\n", 201),
        (b"a,b\n123456,6\n", 413),
    ],
)
def test_upload_enforces_file_limit_below_at_and_over_boundary(
    tmp_path: Path,
    settings_factory: Any,
    payload: bytes,
    expected_status: int,
) -> None:
    settings: Settings = settings_factory(
        workspace_dir=tmp_path / "workspace",
        max_upload_bytes=12,
    )
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_id = _create_project(client)
        response = _upload(client, project_id, "boundary.csv", payload)
        assert response.status_code == expected_status
        if expected_status == 413:
            assert response.json()["code"] == "PAYLOAD_TOO_LARGE"
        else:
            assert response.json()["status"] == "stored"


@pytest.mark.parametrize(
    "content_type",
    [
        "multipart/form-data; boundary=xadb-valid-form",
        "multipart/form-data ; boundary=xadb-valid-form",
        "MULTIPART/FORM-DATA; boundary=xadb-valid-form",
        "multipart/form-data\t; boundary=xadb-valid-form",
        "multipart/form-data ;\tboundary=xadb-valid-form",
        "multipart/form-data\t;\tboundary=xadb-valid-form",
    ],
)
def test_upload_accepts_multipart_media_types_recognized_by_pinned_parser(
    source_context: tuple[FastAPI, TestClient, Path],
    content_type: str,
) -> None:
    _app, client, _import_root = source_context
    project_id = _create_project(client)
    boundary = "xadb-valid-form"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="valid.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
        "id,value\r\n1,synthetic\r\n"
        f"\r\n--{boundary}--\r\n"
    ).encode("ascii")

    response = client.post(
        f"/api/v1/projects/{project_id}/sources",
        content=body,
        headers={**WRITE_HEADERS, "Content-Type": content_type},
    )

    assert response.status_code == 201, response.text
    assert response.json()["status"] == "stored"


@pytest.mark.parametrize("extra_bytes", [0, 1])
def test_actual_upload_asgi_body_cap_accepts_exact_limit_and_rejects_first_excess_byte(
    tmp_path: Path,
    settings_factory: Any,
    extra_bytes: int,
) -> None:
    import asyncio

    import httpx

    from app.core.upload_limits import MAX_MULTIPART_OVERHEAD_BYTES

    max_file_bytes = 12
    settings: Settings = settings_factory(
        workspace_dir=tmp_path / "workspace",
        max_upload_bytes=max_file_bytes,
    )
    app = create_app(settings)
    boundary = "xadb-exact-body-cap"
    file_start = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="exact.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode("ascii")
    file_payload = b"a,b\n12345,6\n"
    assert len(file_payload) == max_file_bytes
    file_end = b"\r\n"
    padding_start = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="padding"\r\n\r\n'
    ).encode("ascii")
    body_end = f"\r\n--{boundary}--\r\n".encode("ascii")
    padding_size = (
        max_file_bytes
        + MAX_MULTIPART_OVERHEAD_BYTES
        - len(file_start)
        - len(file_payload)
        - len(file_end)
        - len(padding_start)
        - len(body_end)
    )
    assert padding_size >= 0
    body = (
        file_start
        + file_payload
        + file_end
        + padding_start
        + b"p" * (padding_size + extra_bytes)
        + body_end
    )
    expected_status = 201 if extra_bytes == 0 else 413
    assert len(body) == max_file_bytes + MAX_MULTIPART_OVERHEAD_BYTES + extra_bytes

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client)
        transport = httpx.ASGITransport(app=app)

        async def post_upload():
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://127.0.0.1:8000",
            ) as async_client:
                return await async_client.post(
                    f"/api/v1/projects/{project_id}/sources",
                    content=body,
                    headers={
                        **WRITE_HEADERS,
                        "Content-Type": f"multipart/form-data; boundary={boundary}",
                    },
                )

        response = asyncio.run(post_upload())

        assert response.status_code == expected_status, response.text
        if expected_status == 201:
            assert response.json()["size_bytes"] == max_file_bytes
            assert _table_count(app, "source_files") == 1
        else:
            assert response.json()["code"] == "PAYLOAD_TOO_LARGE"
            assert _table_count(app, "source_files") == 0


def test_upload_body_limit_bounds_multipart_parser_input_without_content_length(
    tmp_path: Path,
) -> None:
    from app.core.upload_limits import MAX_MULTIPART_OVERHEAD_BYTES, UploadRequestBodyLimit

    cap = 8
    forwarded = bytearray()
    body_chunks = [b"1234", b"5678", b"oversized remainder"]
    messages = iter(
        [{"type": "http.request", "body": body, "more_body": True} for body in body_chunks]
        + [{"type": "http.request", "body": b"", "more_body": False}]
    )
    received: list[dict[str, Any]] = []

    async def receive():
        return next(messages)

    async def send(message: dict[str, Any]) -> None:
        received.append(message)

    async def parser_app(_scope, parser_receive, _send) -> None:
        while True:
            message = await parser_receive()
            forwarded.extend(message.get("body", b""))
            if not message.get("more_body", False):
                break

    limit = UploadRequestBodyLimit(parser_app, max_file_bytes=4, max_overhead_bytes=4)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources",
        "headers": [(b"content-type", b"multipart/form-data; boundary=test")],
        "state": {"request_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
    }

    import asyncio

    asyncio.run(limit(scope, receive, send))

    assert len(forwarded) == cap
    assert len(forwarded) < sum(map(len, body_chunks))
    assert received[0]["type"] == "http.response.start"
    assert received[0]["status"] == 413
    assert received[0]["headers"]
    assert MAX_MULTIPART_OVERHEAD_BYTES == 64 * 1024
    response_body = json.loads(received[1]["body"])
    assert response_body["code"] == "PAYLOAD_TOO_LARGE"
    assert response_body["status"] == 413


@pytest.mark.parametrize(
    ("first_content_type", "second_content_type"),
    [
        (b"multipart/form-data; boundary=test", b"application/json"),
        (b"application/json", b"multipart/form-data; boundary=test"),
    ],
)
def test_duplicate_content_type_is_rejected_before_multipart_parsing(
    monkeypatch: pytest.MonkeyPatch,
    first_content_type: bytes,
    second_content_type: bytes,
) -> None:
    import asyncio
    import tempfile

    from starlette import formparsers

    from app.core.upload_limits import UploadRequestBodyLimit

    spooled_files: list[Any] = []
    parser_calls: list[bool] = []
    downstream_calls: list[bool] = []
    received_calls: list[bool] = []
    response_messages: list[dict[str, Any]] = []
    original_spooled_file = tempfile.SpooledTemporaryFile

    def track_spooled_file(*args: Any, **kwargs: Any):
        file = original_spooled_file(*args, **kwargs)
        spooled_files.append(file)
        return file

    async def track_parse(_parser: Any):
        parser_calls.append(True)
        return formparsers.FormData([])

    async def parser_app(scope: Any, _receive: Any, _send: Any) -> None:
        downstream_calls.append(True)
        parser = formparsers.MultiPartParser(
            formparsers.Headers(raw=scope["headers"]),
            _empty_upload_stream(),
        )
        await parser.parse()

    async def receive() -> dict[str, Any]:
        received_calls.append(True)
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        response_messages.append(message)

    async def _empty_upload_stream():
        yield b""

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track_spooled_file)
    monkeypatch.setattr(formparsers.MultiPartParser, "parse", track_parse)
    middleware = UploadRequestBodyLimit(parser_app, max_file_bytes=4)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources",
        "headers": [
            (b"content-type", first_content_type),
            (b"content-type", second_content_type),
        ],
        "state": {"request_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
    }

    asyncio.run(middleware(scope, receive, send))

    assert downstream_calls == []
    assert parser_calls == []
    assert received_calls == []
    assert spooled_files == []
    assert response_messages[0]["type"] == "http.response.start"
    assert response_messages[0]["status"] == 400
    assert dict(response_messages[0]["headers"])[b"content-type"] == b"application/problem+json"
    body = json.loads(response_messages[1]["body"])
    assert body["code"] == "DUPLICATE_CONTENT_TYPE"
    assert body["status"] == 400


@pytest.mark.parametrize(
    ("first_content_type", "second_content_type"),
    [
        ("multipart/form-data; boundary=test", "application/json"),
        ("application/json", "multipart/form-data; boundary=test"),
    ],
)
def test_real_upload_asgi_rejects_duplicate_content_type_before_parser_or_spooling(
    source_context: tuple[FastAPI, TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
    first_content_type: str,
    second_content_type: str,
) -> None:
    import asyncio
    import tempfile

    import httpx
    from starlette import formparsers

    app, client, _import_root = source_context
    project_id = _create_project(client)
    parser_calls: list[bool] = []
    spooled_files: list[Any] = []
    original_parse = formparsers.MultiPartParser.parse
    original_spooled_file = tempfile.SpooledTemporaryFile

    async def track_parse(parser: Any):
        parser_calls.append(True)
        return await original_parse(parser)

    def track_spooled_file(*args: Any, **kwargs: Any):
        file = original_spooled_file(*args, **kwargs)
        spooled_files.append(file)
        return file

    monkeypatch.setattr(formparsers.MultiPartParser, "parse", track_parse)
    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track_spooled_file)

    async def send_request():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://127.0.0.1:8000",
        ) as async_client:
            return await async_client.post(
                f"/api/v1/projects/{project_id}/sources",
                content=b"--test--\r\n",
                headers=[
                    *WRITE_HEADERS.items(),
                    ("Content-Type", first_content_type),
                    ("Content-Type", second_content_type),
                ],
            )

    response = asyncio.run(send_request())

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "DUPLICATE_CONTENT_TYPE"
    assert parser_calls == []
    assert spooled_files == []
    assert _table_count(app, "source_files") == 0


@pytest.mark.parametrize(
    "content_type",
    [
        b"multipart/form-data; boundary=xadb-body-cap",
        b"multipart/form-data ; boundary=xadb-body-cap",
        b"MULTIPART/FORM-DATA; boundary=xadb-body-cap",
        b"multipart/form-data\t; boundary=xadb-body-cap",
        b"multipart/form-data ;\tboundary=xadb-body-cap",
    ],
)
def test_upload_route_caps_raw_body_before_starlette_for_content_type_variants(
    monkeypatch: pytest.MonkeyPatch,
    content_type: bytes,
) -> None:
    import asyncio
    import tempfile

    from starlette import formparsers
    from starlette.requests import Request

    from app.core.upload_limits import UploadRequestBodyLimit

    boundary = "xadb-body-cap"
    prefix = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="guard.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode("ascii")
    chunks = iter(
        [
            {"type": "http.request", "body": prefix, "more_body": True},
            {"type": "http.request", "body": b"a" * 32, "more_body": True},
            {"type": "http.request", "body": b"b" * 32, "more_body": True},
            {"type": "http.request", "body": b"c" * 32, "more_body": True},
            {
                "type": "http.request",
                "body": f"\r\n--{boundary}--\r\n".encode("ascii"),
                "more_body": False,
            },
        ]
    )
    response_messages: list[dict[str, Any]] = []
    raw_receive_calls: list[bool] = []
    downstream_receivers: list[Any] = []
    parser_calls: list[bool] = []
    spooled_files: list[Any] = []
    original_spooled_file = tempfile.SpooledTemporaryFile
    original_parse = formparsers.MultiPartParser.parse

    def track_spooled_file(*args: Any, **kwargs: Any):
        file = original_spooled_file(*args, **kwargs)
        spooled_files.append(file)
        return file

    async def track_parse(parser: Any):
        parser_calls.append(True)
        return await original_parse(parser)

    async def raw_receive() -> dict[str, Any]:
        raw_receive_calls.append(True)
        return next(chunks)

    async def downstream(scope: Any, receive: Any, _send: Any) -> None:
        downstream_receivers.append(receive)
        request = Request(scope, receive)
        await request.form()

    async def send(message: dict[str, Any]) -> None:
        response_messages.append(message)

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track_spooled_file)
    monkeypatch.setattr(formparsers.MultiPartParser, "spool_max_size", 16)
    monkeypatch.setattr(formparsers.MultiPartParser, "parse", track_parse)
    middleware = UploadRequestBodyLimit(
        downstream,
        max_file_bytes=32,
        max_overhead_bytes=128,
    )
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources",
        "headers": [(b"content-type", content_type)],
        "state": {"request_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
    }

    asyncio.run(middleware(scope, raw_receive, send))

    assert len(downstream_receivers) == 1
    assert downstream_receivers[0] is not raw_receive
    assert raw_receive_calls
    assert parser_calls == [True]
    assert spooled_files
    assert all(file._rolled for file in spooled_files)
    assert all(file.closed for file in spooled_files)
    assert response_messages[0]["type"] == "http.response.start"
    assert response_messages[0]["status"] == 413
    assert dict(response_messages[0]["headers"])[b"content-type"] == b"application/problem+json"
    body = json.loads(response_messages[1]["body"])
    assert body["code"] == "PAYLOAD_TOO_LARGE"
    assert body["status"] == 413


@pytest.mark.parametrize("content_type", [None, b"application/json"])
@pytest.mark.parametrize("root_path", ["", "/gateway"])
def test_upload_route_body_limit_applies_without_multipart_content_type(
    content_type: bytes | None,
    root_path: str,
) -> None:
    import asyncio

    from app.core.upload_limits import UploadRequestBodyLimit

    forwarded = bytearray()
    chunks = iter(
        [
            {"type": "http.request", "body": b"123456", "more_body": True},
            {"type": "http.request", "body": b"7890", "more_body": False},
        ]
    )
    response_messages: list[dict[str, Any]] = []
    downstream_receivers: list[Any] = []

    async def raw_receive() -> dict[str, Any]:
        return next(chunks)

    async def downstream(_scope: Any, receive: Any, _send: Any) -> None:
        downstream_receivers.append(receive)
        while True:
            message = await receive()
            forwarded.extend(message.get("body", b""))
            if not message.get("more_body", False):
                break

    async def send(message: dict[str, Any]) -> None:
        response_messages.append(message)

    headers = [] if content_type is None else [(b"content-type", content_type)]
    scope = {
        "type": "http",
        "method": "POST",
        "path": f"{root_path}/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources",
        "root_path": root_path,
        "headers": headers,
        "state": {"request_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
    }
    middleware = UploadRequestBodyLimit(
        downstream,
        max_file_bytes=4,
        max_overhead_bytes=4,
    )

    asyncio.run(middleware(scope, raw_receive, send))

    assert len(downstream_receivers) == 1
    assert downstream_receivers[0] is not raw_receive
    assert bytes(forwarded) == b"123456"
    assert response_messages[0]["status"] == 413
    assert json.loads(response_messages[1]["body"])["code"] == "PAYLOAD_TOO_LARGE"


def test_unrelated_post_route_is_not_body_limited() -> None:
    import asyncio

    from app.core.upload_limits import UploadRequestBodyLimit

    body = b"this route is outside the upload guard"
    messages = iter([{"type": "http.request", "body": body, "more_body": False}])
    forwarded = bytearray()
    response_messages: list[dict[str, Any]] = []
    raw_receive_calls: list[bool] = []
    downstream_receivers: list[Any] = []

    async def raw_receive() -> dict[str, Any]:
        raw_receive_calls.append(True)
        return next(messages)

    async def downstream(_scope: Any, receive: Any, send: Any) -> None:
        downstream_receivers.append(receive)
        message = await receive()
        forwarded.extend(message["body"])
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def send(message: dict[str, Any]) -> None:
        response_messages.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources/import-path",
        "headers": [(b"content-type", b"application/json")],
    }
    middleware = UploadRequestBodyLimit(
        downstream,
        max_file_bytes=4,
        max_overhead_bytes=4,
    )

    asyncio.run(middleware(scope, raw_receive, send))

    assert downstream_receivers == [raw_receive]
    assert raw_receive_calls == [True]
    assert bytes(forwarded) == body
    assert response_messages[0]["status"] == 204


@pytest.mark.parametrize(
    "content_length",
    [None, b"1", b"not-a-number", b"999999999"],
)
def test_upload_body_limit_cannot_be_bypassed_by_missing_or_misleading_length(
    content_length: bytes | None,
) -> None:
    from app.core.upload_limits import UploadRequestBodyLimit

    forwarded = bytearray()
    chunks = iter(
        [
            {"type": "http.request", "body": b"123456", "more_body": True},
            {"type": "http.request", "body": b"7890", "more_body": False},
        ]
    )
    response_messages: list[dict[str, Any]] = []

    async def receive():
        return next(chunks)

    async def send(message: dict[str, Any]) -> None:
        response_messages.append(message)

    async def parser_app(_scope, parser_receive, _send) -> None:
        while True:
            message = await parser_receive()
            forwarded.extend(message.get("body", b""))
            if not message.get("more_body", False):
                break

    headers = [(b"content-type", b"multipart/form-data; boundary=test")]
    if content_length is not None:
        headers.append((b"content-length", content_length))
    app = UploadRequestBodyLimit(parser_app, max_file_bytes=4, max_overhead_bytes=4)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources",
        "headers": headers,
        "state": {"request_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
    }

    import asyncio

    asyncio.run(app(scope, receive, send))

    assert len(forwarded) == 6
    assert response_messages[0]["status"] == 413
    assert json.loads(response_messages[1]["body"])["code"] == "PAYLOAD_TOO_LARGE"


@pytest.mark.parametrize(
    ("body", "expected_status"),
    [(b"12345678", 204), (b"123456789", 413)],
)
def test_upload_body_limit_accepts_exact_cap_and_rejects_first_excess_byte(
    body: bytes,
    expected_status: int,
) -> None:
    import asyncio

    from app.core.upload_limits import UploadRequestBodyLimit

    chunks = iter([{"type": "http.request", "body": body, "more_body": False}])
    forwarded = bytearray()
    response_messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return next(chunks)

    async def downstream(_scope: Any, limited_receive: Any, send: Any) -> None:
        message = await limited_receive()
        forwarded.extend(message.get("body", b""))
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def send(message: dict[str, Any]) -> None:
        response_messages.append(message)

    middleware = UploadRequestBodyLimit(
        downstream,
        max_file_bytes=4,
        max_overhead_bytes=4,
    )
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources",
        "headers": [(b"content-length", b"999999")],
    }

    asyncio.run(middleware(scope, receive, send))

    assert response_messages[0]["status"] == expected_status
    if expected_status == 204:
        assert bytes(forwarded) == body
    else:
        assert forwarded == b""
        assert json.loads(response_messages[1]["body"])["code"] == "PAYLOAD_TOO_LARGE"


def test_upload_body_limit_does_not_suppress_unrelated_downstream_cleanup_error() -> None:
    import asyncio

    from app.core.upload_limits import UploadRequestBodyLimit, _RequestBodyLimitExceeded

    messages = iter([{"type": "http.request", "body": b"123456789", "more_body": False}])
    responses: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return next(messages)

    async def send(message: dict[str, Any]) -> None:
        responses.append(message)

    async def downstream(_scope: Any, limited_receive: Any, _send: Any) -> None:
        # Model a parser that observes the limit, attempts cleanup, and then
        # encounters an unrelated cleanup failure.
        with pytest.raises(_RequestBodyLimitExceeded):
            await limited_receive()
        raise RuntimeError("simulated multipart cleanup failure")

    middleware = UploadRequestBodyLimit(
        downstream,
        max_file_bytes=4,
        max_overhead_bytes=4,
    )
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources",
        "headers": [(b"content-type", b"multipart/form-data; boundary=test")],
    }

    with pytest.raises(RuntimeError, match="simulated multipart cleanup failure"):
        asyncio.run(middleware(scope, receive, send))

    assert responses == []


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        (
            b"multipart/form-data",
            b'--missing-boundary\r\nContent-Disposition: form-data; name="file"; '
            b'filename="invalid.csv"\r\nContent-Type: text/csv\r\n\r\na,b\r\n'
            b"--missing-boundary--\r\n",
        ),
        (
            b"multipart/form-data; boundary=expected-boundary",
            b'--expected-boundary\r\nContent-Disposition: form-data; name="file"; '
            b'filename="invalid.csv"\r\nContent-Type: text/csv\r\n\r\na,b\r\n'
            b"--unexpected-boundary--\r\n",
        ),
    ],
)
def test_malformed_multipart_upload_does_not_persist_or_leak_spooled_files(
    source_context: tuple[FastAPI, TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
    content_type: bytes,
    body: bytes,
) -> None:
    import tempfile

    from starlette import formparsers

    app, client, _import_root = source_context
    project_id = _create_project(client)
    spooled_files: list[Any] = []
    original_spooled_file = tempfile.SpooledTemporaryFile

    def track_spooled_file(*args: Any, **kwargs: Any):
        file = original_spooled_file(*args, **kwargs)
        spooled_files.append(file)
        return file

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track_spooled_file)
    response = client.post(
        f"/api/v1/projects/{project_id}/sources",
        content=body,
        headers={**WRITE_HEADERS, "Content-Type": content_type.decode("ascii")},
    )

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")
    assert _table_count(app, "source_files") == 0
    assert not list(app.state.workspace.project_dir(project_id).glob("staging/*"))
    assert all(file.closed for file in spooled_files), (
        f"status={response.status_code} body={response.text} "
        f"spooled_files={[file.closed for file in spooled_files]}"
    )


@pytest.mark.parametrize("content_length", [None, "1", "not-a-number", "999999999"])
def test_oversized_multipart_is_rejected_before_unbounded_spooling_and_spool_is_closed(
    tmp_path: Path,
    settings_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
    content_length: str | None,
) -> None:
    import asyncio
    import tempfile

    import httpx
    from starlette import formparsers

    settings: Settings = settings_factory(
        workspace_dir=tmp_path / "workspace",
        max_upload_bytes=12,
    )
    app = create_app(settings)
    original_spooled_file = tempfile.SpooledTemporaryFile
    spooled_files: list[Any] = []

    def track_spooled_file(*args: Any, **kwargs: Any):
        file = original_spooled_file(*args, **kwargs)
        spooled_files.append(file)
        return file

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track_spooled_file)
    monkeypatch.setattr(formparsers.MultiPartParser, "spool_max_size", 16)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client)
        boundary = "xadb-test-boundary"
        prefix = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="large.csv"\r\n'
            "Content-Type: text/csv\r\n\r\n"
        ).encode("ascii")

        async def content():
            yield prefix + b"a,b\n0123456789\n"
            for _ in range(20):
                yield b"x" * 4096
            yield f"\r\n--{boundary}--\r\n".encode("ascii")

        async def send_upload():
            transport = httpx.ASGITransport(app=app)
            headers = {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Origin": "http://localhost:5173",
                "X-XADB-Client": "web",
            }
            if content_length is not None:
                headers["Content-Length"] = content_length
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://127.0.0.1:8000",
            ) as async_client:
                return await async_client.post(
                    f"/api/v1/projects/{project_id}/sources",
                    content=content(),
                    headers=headers,
                )

        response = asyncio.run(send_upload())

    assert spooled_files, response.text
    assert response.status_code == 413, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "PAYLOAD_TOO_LARGE"
    assert spooled_files
    assert all(file.closed for file in spooled_files)
    assert all(file._rolled for file in spooled_files)
    with app.state.database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM source_files").fetchone()[0] == 0
        assert app.state.audit_service.verify_chain(connection).ok


@pytest.mark.parametrize("interrupt_kind", ["disconnect", "cancel"])
def test_upload_middleware_closes_rolled_temporary_file_on_disconnect_or_cancellation(
    monkeypatch: pytest.MonkeyPatch,
    interrupt_kind: str,
) -> None:
    import asyncio
    import tempfile

    from starlette import formparsers
    from starlette.requests import ClientDisconnect, Request

    from app.core.upload_limits import UploadRequestBodyLimit

    original_spooled_file = tempfile.SpooledTemporaryFile
    spooled_files: list[Any] = []
    downstream_receivers: list[Any] = []
    response_messages: list[dict[str, Any]] = []
    receive_count = 0

    def track_spooled_file(*args: Any, **kwargs: Any):
        file = original_spooled_file(*args, **kwargs)
        spooled_files.append(file)
        return file

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track_spooled_file)
    monkeypatch.setattr(formparsers.MultiPartParser, "spool_max_size", 16)
    boundary = "xadb-cancel-boundary"
    prefix = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="cancel.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode("ascii")

    async def receive() -> dict[str, Any]:
        nonlocal receive_count
        receive_count += 1
        if receive_count == 1:
            return {
                "type": "http.request",
                "body": prefix + b"a,b\n" + b"x" * 128,
                "more_body": True,
            }
        if interrupt_kind == "disconnect":
            return {"type": "http.disconnect"}
        raise asyncio.CancelledError()

    async def downstream(scope: Any, limited_receive: Any, _send: Any) -> None:
        downstream_receivers.append(limited_receive)
        request = Request(scope, limited_receive)
        await request.form()

    async def send(message: dict[str, Any]) -> None:
        response_messages.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources",
        "headers": [(b"content-type", f"multipart/form-data; boundary={boundary}".encode())],
    }
    middleware = UploadRequestBodyLimit(
        downstream,
        max_file_bytes=1024,
        max_overhead_bytes=128,
    )
    expected_exception = (
        ClientDisconnect if interrupt_kind == "disconnect" else asyncio.CancelledError
    )

    with pytest.raises(expected_exception):
        asyncio.run(middleware(scope, receive, send))

    assert downstream_receivers
    assert downstream_receivers[0] is not receive
    assert spooled_files
    assert all(file._rolled for file in spooled_files)
    assert all(file.closed for file in spooled_files)
    assert response_messages == []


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
    supported_dir_fd = set(os.supports_dir_fd)
    supported_dir_fd.add(replace_path_before_open)
    monkeypatch.setattr(paths_module.os, "supports_dir_fd", supported_dir_fd)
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
            "cancelled": 0,
            "integrity_mismatch": 0,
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
        response = recovered_client.get(f"/api/v1/projects/{project_id}/sources/{source_id}")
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
