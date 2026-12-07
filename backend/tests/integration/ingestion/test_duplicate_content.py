from __future__ import annotations

import io
import json
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.audit.service import AuditService
from app.config import Settings
from app.core.actors import Actor
from app.core.clock import SystemClock
from app.core.errors import DomainError
from app.core.ids import new_ulid
from app.ingestion.models import ImportPathIn
from app.ingestion.service import IdempotencyContext, SourceService
from app.ingestion.sniff_magic import detect_source_format
from app.ingestion.upload import copy_stream_to_staging, set_read_only
from app.main import create_app
from app.projects.models import ProjectCreate
from app.storage.sqlite import Database
from app.storage.workspace import Workspace


def _receive_upload_in_process(
    workspace_root: str,
    project_id: str,
    filename: str,
    payload: bytes,
    start_barrier: Any,
) -> tuple[str, str | None, str, str]:
    settings = Settings(_env_file=None, workspace_dir=Path(workspace_root))
    workspace = Workspace(settings.workspace_dir)
    database = Database(workspace.database_path)
    source_service = SourceService(
        database,
        workspace,
        AuditService(clock=SystemClock()),
        settings,
        clock=SystemClock(),
    )
    start_barrier.wait(timeout=30)
    try:
        source = source_service.receive_upload(project_id, io.BytesIO(payload), filename)
    except DomainError as error:
        return ("error", error.code, error.detail, "")
    with database.connection() as connection:
        row = source_service.repository.get(connection, source.id)
        assert row is not None
        return (
            source.id,
            source.duplicate_of,
            str(row["sha256"]),
            str(row["stored_rel_path"]),
        )


def _recover_interrupted_in_process(workspace_root: str, start_barrier: Any) -> str:
    settings = Settings(_env_file=None, workspace_dir=Path(workspace_root))
    workspace = Workspace(workspace_root)
    source_service = SourceService(
        Database(workspace.database_path),
        workspace,
        AuditService(clock=SystemClock()),
        settings,
        clock=SystemClock(),
    )
    start_barrier.wait(timeout=30)
    source_service.recover_interrupted()
    return "recovered"


def _import_path_with_idempotency_in_process(
    workspace_root: str,
    import_root: str,
    project_id: str,
    start_barrier: Any,
) -> tuple[str, bool, str | None]:
    settings = Settings(
        _env_file=None,
        workspace_dir=Path(workspace_root),
        import_roots={"samples": import_root},
    )
    workspace = Workspace(workspace_root)
    service = SourceService(
        Database(workspace.database_path),
        workspace,
        AuditService(clock=SystemClock()),
        settings,
        clock=SystemClock(),
    )
    command = ImportPathIn(root_id="samples", relative_path="same.csv")
    context = IdempotencyContext(
        key="same-cross-process-key",
        method="POST",
        path=f"/api/v1/projects/{project_id}/sources/import-path",
        request_body=command.model_dump(mode="json"),
    )
    start_barrier.wait(timeout=30)
    result = service.import_from_path(project_id, command, idempotency=context)
    return (result.response_body or "", result.replay, result.source.id if result.source else None)


def _upload_paused_before_manifest(
    workspace_root: str,
    project_id: str,
    payload: bytes,
    paused: Any,
    release: Any,
) -> str:
    settings = Settings(_env_file=None, workspace_dir=Path(workspace_root))
    workspace = Workspace(workspace_root)
    service = SourceService(
        Database(workspace.database_path),
        workspace,
        AuditService(clock=SystemClock()),
        settings,
        clock=SystemClock(),
    )
    complete_manifest = service._complete_manifest

    def pause_before_manifest(stage_dir: Path, manifest: Any, staged_path: Path) -> None:
        paused.set()
        if not release.wait(timeout=30):
            raise TimeoutError("The test did not release the staged upload.")
        complete_manifest(stage_dir, manifest, staged_path)

    service._complete_manifest = pause_before_manifest  # type: ignore[method-assign]
    source = service.receive_upload(project_id, io.BytesIO(payload), "active.csv")
    return source.id


def _recover_and_signal(workspace_root: str, started: Any) -> str:
    settings = Settings(_env_file=None, workspace_dir=Path(workspace_root))
    workspace = Workspace(workspace_root)
    service = SourceService(
        Database(workspace.database_path),
        workspace,
        AuditService(clock=SystemClock()),
        settings,
        clock=SystemClock(),
    )
    started.set()
    service.recover_interrupted()
    return "recovered"


def test_duplicate_content_reuses_original_path_without_rewriting_existing_source(
    tmp_path: Path, settings_factory: Any
) -> None:
    body = b"id,name\n1,alpha\n"
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Duplicate test"), Actor())
        first = app.state.source_service.receive_upload(project.id, io.BytesIO(body), "first.csv")
        with app.state.database.connection() as connection:
            first_row = connection.execute(
                "SELECT * FROM source_files WHERE id = ?", (first.id,)
            ).fetchone()
            assert first_row is not None
            original_path = app.state.workspace.resolve_relative(first_row["stored_rel_path"])
            original_before = original_path.read_bytes()
        second = app.state.source_service.receive_upload(project.id, io.BytesIO(body), "second.csv")

        assert second.id != first.id
        assert second.duplicate_of == first.id
        assert original_path.read_bytes() == original_before
        with app.state.database.connection() as connection:
            rows = connection.execute(
                "SELECT stored_rel_path, duplicate_of FROM source_files WHERE project_id = ?",
                (project.id,),
            ).fetchall()
        assert len(rows) == 2
        assert rows[0]["stored_rel_path"] == rows[1]["stored_rel_path"]
        assert not app.state.workspace.staging_dir(project.id, second.id).exists()
        originals = [
            item
            for item in (app.state.workspace.project_dir(project.id) / "originals").rglob("*")
            if item.is_file()
        ]
        assert originals == [original_path]
        assert original_path.read_bytes() == body


def test_duplicate_found_during_store_removes_racing_unreferenced_artifact(
    tmp_path: Path,
    settings_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = b"id,name\n1,alpha\n"
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Duplicate race"), Actor())
        first = app.state.source_service.receive_upload(project.id, io.BytesIO(body), "first.csv")
        repository = app.state.source_service.repository
        original_lookup = repository.stored_by_hash
        lookup_count = 0

        def miss_first_lookup(connection, project_id: str, sha256: str):
            nonlocal lookup_count
            lookup_count += 1
            if lookup_count == 1:
                # Model another worker committing the same content after this
                # request's pre-finalization lookup and before its DB transaction.
                return None
            return original_lookup(connection, project_id, sha256)

        monkeypatch.setattr(repository, "stored_by_hash", miss_first_lookup)
        second = app.state.source_service.receive_upload(project.id, io.BytesIO(body), "second.csv")

        assert lookup_count == 2
        assert second.id != first.id
        assert second.duplicate_of == first.id
        with app.state.database.connection() as connection:
            rows = connection.execute(
                "SELECT stored_rel_path, duplicate_of FROM source_files WHERE project_id = ?",
                (project.id,),
            ).fetchall()
        assert len(rows) == 2
        assert rows[0]["stored_rel_path"] == rows[1]["stored_rel_path"]
        assert rows[1]["duplicate_of"] == first.id
        assert not app.state.source_service.workspace.staging_dir(project.id, second.id).exists()
        originals = [
            item
            for item in (
                app.state.source_service.workspace.project_dir(project.id) / "originals"
            ).rglob("*")
            if item.is_file()
        ]
        assert len(originals) == 1
        assert originals[0].read_bytes() == body


@pytest.mark.parametrize(
    ("same_content", "same_filename"),
    [(True, False), (False, False), (True, True)],
    ids=["same-content", "distinct-content", "same-filename"],
)
def test_separate_process_intakes_preserve_deduplication_and_artifacts(
    tmp_path: Path,
    settings_factory: Any,
    same_content: bool,
    same_filename: bool,
) -> None:
    workspace_root = tmp_path / "workspace"
    app = create_app(settings_factory(workspace_dir=workspace_root))
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Process intake"), Actor())
        first_payload = b"id,name\n1,alpha\n"
        second_payload = first_payload if same_content else b"id,name\n2,beta\n"
        context = get_context("spawn")
        with context.Manager() as manager:
            start_barrier = manager.Barrier(2)
            with ProcessPoolExecutor(max_workers=2, mp_context=context) as executor:
                first_future = executor.submit(
                    _receive_upload_in_process,
                    str(workspace_root),
                    project.id,
                    "same.csv" if same_filename else "first.csv",
                    first_payload,
                    start_barrier,
                )
                second_future = executor.submit(
                    _receive_upload_in_process,
                    str(workspace_root),
                    project.id,
                    "same.csv" if same_filename else "second.csv",
                    second_payload,
                    start_barrier,
                )
                results = [first_future.result(timeout=60), second_future.result(timeout=60)]

        first, second = results
        assert first[0] != "error" and second[0] != "error", results
        with app.state.database.connection() as connection:
            rows = connection.execute(
                "SELECT id, sha256, stored_rel_path, duplicate_of FROM source_files "
                "WHERE project_id = ? AND status = 'stored' ORDER BY original_name",
                (project.id,),
            ).fetchall()
            assert app.state.audit_service.verify_chain(connection).ok
        originals = [
            item
            for item in (app.state.workspace.project_dir(project.id) / "originals").rglob("*")
            if item.is_file()
        ]

        assert len(rows) == 2
        assert len(originals) == (1 if same_content else 2)
        assert all(
            not app.state.workspace.staging_dir(project.id, str(row["id"])).exists() for row in rows
        )
        if same_content:
            assert first[2] == second[2]
            assert first[3] == second[3]
            assert sum(row["duplicate_of"] is None for row in rows) == 1
            assert sum(row["duplicate_of"] is not None for row in rows) == 1
        else:
            assert first[2] != second[2]
            assert first[3] != second[3]
            assert all(row["duplicate_of"] is None for row in rows)


def test_separate_process_startup_recovery_is_idempotent(
    tmp_path: Path,
    settings_factory: Any,
) -> None:
    workspace_root = tmp_path / "workspace"
    app = create_app(settings_factory(workspace_dir=workspace_root))
    payload = b"id,name\n1,recover\n"
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Recovery race"), Actor())
        source_id = new_ulid()
        source_service = app.state.source_service
        source_service._begin_receive(project.id, source_id, "recover.csv", "upload", Actor())
        stage_dir = app.state.workspace.staging_dir(project.id, source_id)
        stage_dir.mkdir(parents=True)
        staged_path = stage_dir / "payload"
        result = copy_stream_to_staging(io.BytesIO(payload), staged_path, max_bytes=1000)
        set_read_only(staged_path)
        manifest = source_service._initial_manifest(
            source_id=source_id,
            project_id=project.id,
            original_name="recover.csv",
            imported_via="upload",
            detected_format=detect_source_format("recover.csv", staged_path),
            hash_result=result,
            idempotency=None,
        )
        source_service._complete_manifest(stage_dir, manifest, staged_path)

        context = get_context("spawn")
        with context.Manager() as manager:
            barrier = manager.Barrier(2)
            with ProcessPoolExecutor(max_workers=2, mp_context=context) as executor:
                futures = [
                    executor.submit(
                        _recover_interrupted_in_process,
                        str(workspace_root),
                        barrier,
                    )
                    for _ in range(2)
                ]
                assert [future.result(timeout=60) for future in futures] == [
                    "recovered",
                    "recovered",
                ]

        with app.state.database.connection() as connection:
            row = connection.execute(
                "SELECT status FROM source_files WHERE id = ?", (source_id,)
            ).fetchone()
            assert row is not None and row["status"] == "stored"
            assert app.state.audit_service.verify_chain(connection).ok
        assert not stage_dir.exists()
        originals = [
            item
            for item in (app.state.workspace.project_dir(project.id) / "originals").rglob("*")
            if item.is_file()
        ]
        assert len(originals) == 1
        assert originals[0].read_bytes() == payload


def test_separate_process_same_key_path_import_replays_one_committed_result(
    tmp_path: Path,
    settings_factory: Any,
) -> None:
    workspace_root = tmp_path / "workspace"
    import_root = tmp_path / "samples"
    import_root.mkdir()
    (import_root / "same.csv").write_bytes(b"id,name\n1,alpha\n")
    app = create_app(
        settings_factory(
            workspace_dir=workspace_root,
            import_roots={"samples": str(import_root)},
        )
    )
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(
            ProjectCreate(name="Idempotency process"), Actor()
        )
        context = get_context("spawn")
        with context.Manager() as manager:
            start_barrier = manager.Barrier(2)
            with ProcessPoolExecutor(max_workers=2, mp_context=context) as executor:
                futures = [
                    executor.submit(
                        _import_path_with_idempotency_in_process,
                        str(workspace_root),
                        str(import_root),
                        project.id,
                        start_barrier,
                    )
                    for _ in range(2)
                ]
                results = [future.result(timeout=60) for future in futures]

        bodies = [body for body, _, _ in results]
        assert all(bodies)
        assert bodies[0] == bodies[1]
        assert sum(replay for _, replay, _ in results) == 1
        response_ids = {json.loads(body)["id"] for body in bodies}
        assert len(response_ids) == 1
        source_id = next(iter(response_ids))
        with app.state.database.connection() as connection:
            source_count = connection.execute(
                "SELECT COUNT(*) FROM source_files WHERE project_id = ?", (project.id,)
            ).fetchone()[0]
            idempotency_count = connection.execute(
                "SELECT COUNT(*) FROM idempotency_records WHERE key = ?",
                ("same-cross-process-key",),
            ).fetchone()[0]
            source_actions = connection.execute(
                "SELECT action FROM audit_events WHERE object_id = ? ORDER BY seq",
                (source_id,),
            ).fetchall()
            assert app.state.audit_service.verify_chain(connection).ok
        assert source_count == 1
        assert idempotency_count == 1
        assert [row["action"] for row in source_actions] == [
            "source.receive_started",
            "source.stored",
        ]


def test_recovery_in_another_process_waits_for_active_source_intake(
    tmp_path: Path,
    settings_factory: Any,
) -> None:
    workspace_root = tmp_path / "workspace"
    app = create_app(settings_factory(workspace_dir=workspace_root))
    payload = b"id,name\n1,active\n"
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Active recovery"), Actor())
        context = get_context("spawn")
        with context.Manager() as manager:
            intake_paused = manager.Event()
            release_intake = manager.Event()
            recovery_started = manager.Event()
            with ProcessPoolExecutor(max_workers=2, mp_context=context) as executor:
                intake = executor.submit(
                    _upload_paused_before_manifest,
                    str(workspace_root),
                    project.id,
                    payload,
                    intake_paused,
                    release_intake,
                )
                assert intake_paused.wait(timeout=30)
                recovery = executor.submit(
                    _recover_and_signal,
                    str(workspace_root),
                    recovery_started,
                )
                assert recovery_started.wait(timeout=30)
                time.sleep(0.5)
                assert not recovery.done()
                release_intake.set()
                source_id = intake.result(timeout=60)
                assert recovery.result(timeout=60) == "recovered"

        with app.state.database.connection() as connection:
            row = connection.execute(
                "SELECT status FROM source_files WHERE id = ?", (source_id,)
            ).fetchone()
            assert row is not None and row["status"] == "stored"
            assert app.state.audit_service.verify_chain(connection).ok
        assert not app.state.workspace.staging_dir(project.id, source_id).exists()
