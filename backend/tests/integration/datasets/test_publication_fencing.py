from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
from datetime import timedelta
from typing import Any

import pytest

from app.core.clock import utc_timestamp
from app.core.ids import new_ulid
from app.datasets.models import ColumnSchema
from app.datasets.repository import DatasetRepository, PublicationAttemptLost
from app.datasets.service import DatasetService
from app.jobs.service import JobService
from app.storage.locks import ProjectWriterLock
from app.storage.workspace import Workspace

_DIGEST = "a" * 64


def _create_running_job(
    database: Any, frozen_clock: Any, *, project_id: str | None = None, source_id: str | None = None
) -> tuple[str, str, Any, JobService]:
    project_id = project_id or new_ulid()
    source_id = source_id or new_ulid()
    now = utc_timestamp(frozen_clock.now())
    with database.unit_of_work() as connection:
        connection.execute(
            """INSERT INTO projects(
                   id, name, description, name_key, status, created_at, updated_at
               ) VALUES (?, 'fencing fixture', NULL, ?, 'active', ?, ?)""",
            (project_id, f"fencing-{project_id}", now, now),
        )
        connection.execute(
            """INSERT INTO source_files(
                   id, project_id, original_name, stored_rel_path, size_bytes, sha256,
                   detected_format, imported_via, status, integrity_status, created_at
               ) VALUES (?, ?, 'synthetic.csv', ?, 12, ?, 'csv', 'upload', 'stored', 'ok', ?)""",
            (
                source_id,
                project_id,
                f"projects/{project_id}/originals/{source_id}/source.csv",
                _DIGEST,
                now,
            ),
        )
        dataset_id = new_ulid()
        connection.execute(
            """INSERT INTO datasets(id, project_id, name, name_key, description, created_at)
               VALUES (?, ?, 'Fencing Dataset', 'fencing dataset', NULL, ?)""",
            (dataset_id, project_id, now),
        )
    jobs = JobService(database, clock=frozen_clock)
    created = jobs.create_conversion(
        project_id=project_id,
        dataset_id=dataset_id,
        source_id=source_id,
        idempotency_key=f"fencing-{project_id}",
        idempotency_path=(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions"
        ),
        options={},
    )
    job = jobs.claim_next("worker-old", lease_seconds=5)
    assert job is not None and job.id == created.job.id
    return project_id, source_id, job, jobs


def _artifact(
    workspace: Workspace,
    project_id: str,
    kind: str,
    *,
    artifact_id: str | None = None,
    owns_file: bool = True,
) -> dict[str, Any]:
    artifact_id = artifact_id or new_ulid()
    data = f"synthetic {kind} {artifact_id}".encode("ascii")
    path = (
        workspace.artifacts_dir(project_id, kind, artifact_id) / "data.parquet"
        if owns_file
        else workspace.project_dir(project_id) / "originals" / artifact_id / "source.parquet"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        "id": artifact_id,
        "kind": kind,
        "stored_rel_path": workspace.relative_path(path),
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "owns_file": owns_file,
    }


def _insert_pending(
    database: Any,
    repository: DatasetRepository,
    *,
    project_id: str,
    source_id: str,
    job: Any,
    worker_id: str,
    checked_at: str,
    artifacts: tuple[dict[str, Any], ...],
) -> None:
    with database.unit_of_work() as connection:
        repository.insert_pending_artifacts(
            connection,
            project_id=project_id,
            source_id=source_id,
            job_id=job.id,
            worker_id=worker_id,
            fencing_token=job.fencing_token,
            checked_at=checked_at,
            artifacts=artifacts,
            created_at=checked_at,
        )


def _publish(
    connection: sqlite3.Connection,
    repository: DatasetRepository,
    *,
    project_id: str,
    source_id: str,
    job: Any,
    worker_id: str,
    checked_at: str,
    raw_id: str | None,
    typed_id: str,
    version_id: str | None = None,
) -> Any:
    column = ColumnSchema(
        position=0,
        column_id="column_000001",
        name="id",
        logical_type="VARCHAR",
        null_count=0,
        empty_string_count=0,
        type_conflict_count=0,
        inference="full_data_census",
    )
    return repository.publish_version(
        connection,
        project_id=project_id,
        source_id=source_id,
        job_id=job.id,
        worker_id=worker_id,
        fencing_token=job.fencing_token,
        checked_at=checked_at,
        dataset_id=str(job.payload["dataset_id"]),
        version_id=version_id or new_ulid(),
        raw_artifact_id=raw_id,
        parquet_artifact_id=typed_id,
        source_sha256=_DIGEST,
        row_count=1,
        schema=(column,),
        manifest={"schema_version": 1},
        profile_id=new_ulid(),
        profile={},
        context_id=new_ulid(),
        context={"privacy": {"raw_values_included": False}},
        created_at=checked_at,
    )


def test_active_attempt_publishes_once_and_published_artifacts_survive_cleanup(
    database: Any,
    workspace: Workspace,
    frozen_clock: Any,
    settings_factory: Any,
) -> None:
    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    checked_at = utc_timestamp(frozen_clock.now())
    repository = DatasetRepository()
    raw = _artifact(workspace, project_id, "raw_text_parquet")
    typed = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        repository,
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=checked_at,
        artifacts=(raw, typed),
    )

    with database.unit_of_work() as connection:
        version = _publish(
            connection,
            repository,
            project_id=project_id,
            source_id=source_id,
            job=job,
            worker_id="worker-old",
            checked_at=checked_at,
            raw_id=raw["id"],
            typed_id=typed["id"],
        )
        connection.execute(
            """UPDATE jobs SET state = 'succeeded', lease_owner = NULL,
                      lease_expires_at = NULL, finished_at = ? WHERE id = ?""",
            (checked_at, job.id),
        )
    with database.unit_of_work() as connection:
        replay = _publish(
            connection,
            repository,
            project_id=project_id,
            source_id=source_id,
            job=job,
            worker_id="worker-old",
            checked_at=checked_at,
            raw_id=raw["id"],
            typed_id=typed["id"],
            version_id=new_ulid(),
        )
    assert replay.id == version.id
    with database.connection() as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM dataset_versions WHERE job_id = ?", (job.id,)
            ).fetchone()[0]
            == 1
        )
        states = connection.execute(
            "SELECT state, attempt_fencing_token FROM artifacts WHERE job_id = ? ORDER BY id",
            (job.id,),
        ).fetchall()
        assert [(row["state"], row["attempt_fencing_token"]) for row in states] == [
            ("published", job.fencing_token),
            ("published", job.fencing_token),
        ]
    service = DatasetService(database, workspace, settings_factory(workspace_dir=workspace.root))
    service.recover_pending_artifacts()
    service._cleanup_pending_for_attempt(project_id, job.id, job.fencing_token)
    assert workspace.resolve_relative(raw["stored_rel_path"]).is_file()
    assert workspace.resolve_relative(typed["stored_rel_path"]).is_file()
    with database.unit_of_work() as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO dataset_profiles(
                       id, project_id, dataset_version_id, schema_version, profile_json, created_at
                   ) VALUES (?, ?, ?, 1, '{}', ?)""",
                (new_ulid(), new_ulid(), version.id, checked_at),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO dataset_intelligence_contexts(
                       id, project_id, dataset_version_id, schema_version, policy_version,
                       context_json, created_at
                   ) VALUES (?, ?, ?, 1, 1, '{}', ?)""",
                (new_ulid(), new_ulid(), version.id, checked_at),
            )


def test_expired_attempt_cannot_publish_or_clean_newer_attempt_artifacts(
    database: Any,
    workspace: Workspace,
    frozen_clock: Any,
    settings_factory: Any,
) -> None:
    project_id, source_id, old_job, jobs = _create_running_job(database, frozen_clock)
    repository = DatasetRepository()
    old_raw = _artifact(workspace, project_id, "raw_text_parquet")
    old_typed = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        repository,
        project_id=project_id,
        source_id=source_id,
        job=old_job,
        worker_id="worker-old",
        checked_at=utc_timestamp(frozen_clock.now()),
        artifacts=(old_raw, old_typed),
    )

    frozen_clock.advance(timedelta(seconds=6))
    new_job = jobs.claim_next("worker-new", lease_seconds=30)
    assert new_job is not None
    assert new_job.id == old_job.id
    assert new_job.fencing_token == old_job.fencing_token + 1
    with database.unit_of_work() as connection:
        connection.execute(
            "UPDATE jobs SET lease_expires_at = '2099-12-11T00:00:00.000000Z' WHERE id = ?",
            (new_job.id,),
        )
    new_raw = _artifact(workspace, project_id, "raw_text_parquet")
    new_typed = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        repository,
        project_id=project_id,
        source_id=source_id,
        job=new_job,
        worker_id="worker-new",
        checked_at=utc_timestamp(frozen_clock.now()),
        artifacts=(new_raw, new_typed),
    )
    with database.unit_of_work() as connection:
        connection.execute(
            """UPDATE artifacts SET cleanup_in_progress = 1
               WHERE project_id = ? AND job_id = ? AND attempt_fencing_token = ?""",
            (project_id, old_job.id, old_job.fencing_token),
        )

    with pytest.raises(PublicationAttemptLost):
        with database.unit_of_work() as connection:
            _publish(
                connection,
                repository,
                project_id=project_id,
                source_id=source_id,
                job=old_job,
                worker_id="worker-old",
                checked_at=utc_timestamp(frozen_clock.now()),
                raw_id=old_raw["id"],
                typed_id=old_typed["id"],
            )
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0] == 0

    service = DatasetService(database, workspace, settings_factory(workspace_dir=workspace.root))
    service.recover_pending_artifacts()
    assert not workspace.resolve_relative(old_raw["stored_rel_path"]).exists()
    assert not workspace.resolve_relative(old_typed["stored_rel_path"]).exists()
    assert workspace.resolve_relative(new_raw["stored_rel_path"]).is_file()
    assert workspace.resolve_relative(new_typed["stored_rel_path"]).is_file()
    with database.connection() as connection:
        remaining = connection.execute(
            """SELECT id, attempt_fencing_token, state FROM artifacts
               WHERE project_id = ? AND job_id = ? ORDER BY id""",
            (project_id, old_job.id),
        ).fetchall()
        assert {(row["id"], row["attempt_fencing_token"], row["state"]) for row in remaining} == {
            (new_raw["id"], new_job.fencing_token, "publishing"),
            (new_typed["id"], new_job.fencing_token, "publishing"),
        }


def test_pending_owned_artifact_cleanup_uses_hardened_deleter(
    database: Any,
    workspace: Workspace,
    frozen_clock: Any,
    settings_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.datasets import service as dataset_service_module

    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    artifact = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        DatasetRepository(),
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=utc_timestamp(frozen_clock.now()),
        artifacts=(artifact,),
    )
    path = workspace.resolve_relative(artifact["stored_rel_path"])
    calls: list[tuple[str, int | None, str | None]] = []
    real_unlink = dataset_service_module.unlink_artifact_file

    def record_unlink(
        target_workspace: Workspace,
        target_project: str,
        relative_path: str,
        *,
        expected_size_bytes: int | None = None,
        expected_sha256: str | None = None,
    ) -> None:
        calls.append((relative_path, expected_size_bytes, expected_sha256))
        real_unlink(
            target_workspace,
            target_project,
            relative_path,
            expected_size_bytes=expected_size_bytes,
            expected_sha256=expected_sha256,
        )

    monkeypatch.setattr(dataset_service_module, "unlink_artifact_file", record_unlink)
    service = DatasetService(database, workspace, settings_factory(workspace_dir=workspace.root))
    writer_lock = ProjectWriterLock(workspace.project_writer_lock_path(project_id))
    assert writer_lock.try_acquire()
    try:
        service._cleanup_pending_for_attempt(project_id, job.id, job.fencing_token)
    finally:
        writer_lock.release()

    assert calls == [(artifact["stored_rel_path"], artifact["size_bytes"], artifact["sha256"])]
    assert not path.exists()
    with database.connection() as connection:
        assert (
            connection.execute("SELECT 1 FROM artifacts WHERE id = ?", (artifact["id"],)).fetchone()
            is None
        )
        assert (
            connection.execute("SELECT 1 FROM source_files WHERE id = ?", (source_id,)).fetchone()
            is not None
        )


def test_pending_cleanup_preserves_path_referenced_by_another_record(
    database: Any,
    workspace: Workspace,
    frozen_clock: Any,
    settings_factory: Any,
) -> None:
    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    artifact = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        DatasetRepository(),
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=utc_timestamp(frozen_clock.now()),
        artifacts=(artifact,),
    )
    reference_id = new_ulid()
    with database.unit_of_work() as connection:
        connection.execute(
            """INSERT INTO source_files(
                   id, project_id, original_name, stored_rel_path, size_bytes, sha256,
                   detected_format, imported_via, status, integrity_status, created_at
               ) VALUES (?, ?, 'synthetic.csv', ?, ?, ?, 'csv', 'upload', 'stored', 'ok', ?)""",
            (
                reference_id,
                project_id,
                artifact["stored_rel_path"],
                artifact["size_bytes"],
                artifact["sha256"],
                utc_timestamp(frozen_clock.now()),
            ),
        )
    path = workspace.resolve_relative(artifact["stored_rel_path"])
    service = DatasetService(database, workspace, settings_factory(workspace_dir=workspace.root))

    service._cleanup_pending_for_attempt(project_id, job.id, job.fencing_token)

    assert path.is_file()
    with database.connection() as connection:
        row = connection.execute(
            "SELECT state, cleanup_in_progress FROM artifacts WHERE id = ?", (artifact["id"],)
        ).fetchone()
        assert tuple(row) == ("publishing", 0)


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing modes require Windows")
def test_windows_pending_cleanup_sharing_violation_is_retryable(
    database: Any,
    workspace: Workspace,
    frozen_clock: Any,
    settings_factory: Any,
) -> None:
    import ctypes

    from app.deletion import gc

    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    artifact = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        DatasetRepository(),
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=utc_timestamp(frozen_clock.now()),
        artifacts=(artifact,),
    )
    path = workspace.resolve_relative(artifact["stored_rel_path"])
    kernel32, wintypes = gc._windows_api()
    access_read = 0x80000000
    share_read_write = 0x00000001 | 0x00000002
    handle = kernel32.CreateFileW(
        gc._windows_path(path), access_read, share_read_write, None, 3, 0x80, None
    )
    invalid_handle = ctypes.c_void_p(-1).value
    assert handle is not None and int(handle) != invalid_handle
    service = DatasetService(database, workspace, settings_factory(workspace_dir=workspace.root))
    try:
        service._cleanup_pending_for_attempt(project_id, job.id, job.fencing_token)
        assert path.is_file()
        with database.connection() as connection:
            row = connection.execute(
                "SELECT cleanup_in_progress FROM artifacts WHERE id = ?", (artifact["id"],)
            ).fetchone()
            assert int(row[0]) == 1
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))

    service.recover_pending_artifacts()

    assert not path.exists()
    with database.connection() as connection:
        assert (
            connection.execute("SELECT 1 FROM artifacts WHERE id = ?", (artifact["id"],)).fetchone()
            is None
        )


def test_interrupted_pending_cleanup_retries_idempotently(
    database: Any,
    workspace: Workspace,
    frozen_clock: Any,
    settings_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.datasets import service as dataset_service_module

    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    artifact = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        DatasetRepository(),
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=utc_timestamp(frozen_clock.now()),
        artifacts=(artifact,),
    )
    path = workspace.resolve_relative(artifact["stored_rel_path"])
    real_unlink = dataset_service_module.unlink_artifact_file
    first_call = True

    def interrupt_after_delete(*args: Any, **kwargs: Any) -> None:
        nonlocal first_call
        real_unlink(*args, **kwargs)
        if first_call:
            first_call = False
            raise OSError("synthetic interruption after file removal")

    monkeypatch.setattr(dataset_service_module, "unlink_artifact_file", interrupt_after_delete)
    service = DatasetService(database, workspace, settings_factory(workspace_dir=workspace.root))
    service._cleanup_pending_for_attempt(project_id, job.id, job.fencing_token)

    assert not path.exists()
    with database.connection() as connection:
        row = connection.execute(
            "SELECT state, cleanup_in_progress FROM artifacts WHERE id = ?", (artifact["id"],)
        ).fetchone()
        assert tuple(row) == ("publishing", 1)

    monkeypatch.setattr(dataset_service_module, "unlink_artifact_file", real_unlink)
    service.recover_pending_artifacts()

    assert not path.exists()
    with database.connection() as connection:
        assert (
            connection.execute("SELECT 1 FROM artifacts WHERE id = ?", (artifact["id"],)).fetchone()
            is None
        )


@pytest.mark.skipif(os.name != "nt", reason="Windows junction behavior requires Windows")
def test_pending_cleanup_rejects_junction_path_without_deleting_outside_file(
    database: Any,
    workspace: Workspace,
    frozen_clock: Any,
    settings_factory: Any,
) -> None:
    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    artifact = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        DatasetRepository(),
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=utc_timestamp(frozen_clock.now()),
        artifacts=(artifact,),
    )
    path = workspace.resolve_relative(artifact["stored_rel_path"])
    junction = path.parent
    path.unlink()
    junction.rmdir()
    outside = workspace.root.parent / f"outside-{new_ulid()}"
    outside.mkdir()
    outside_file = outside / "data.parquet"
    outside_file.write_bytes(f"synthetic typed_parquet {artifact['id']}".encode("ascii"))
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(outside)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("The Windows host could not create a synthetic directory junction.")
    service = DatasetService(database, workspace, settings_factory(workspace_dir=workspace.root))

    service._cleanup_pending_for_attempt(project_id, job.id, job.fencing_token)

    assert outside_file.read_bytes() == f"synthetic typed_parquet {artifact['id']}".encode("ascii")
    with database.connection() as connection:
        row = connection.execute(
            "SELECT state, cleanup_in_progress FROM artifacts WHERE id = ?", (artifact["id"],)
        ).fetchone()
        assert tuple(row) == ("publishing", 0)
    junction.rmdir()


def test_artifact_insert_rejects_source_job_mismatch(database: Any, frozen_clock: Any) -> None:
    project_id, _source_id, job, _jobs = _create_running_job(database, frozen_clock)
    other_source = new_ulid()
    now = utc_timestamp(frozen_clock.now())
    with database.unit_of_work() as connection:
        connection.execute(
            """INSERT INTO source_files(
                   id, project_id, original_name, stored_rel_path, size_bytes, sha256,
                   detected_format, imported_via, status, integrity_status, created_at
               ) VALUES (?, ?, 'other.csv', ?, 1, ?, 'csv', 'upload', 'stored', 'ok', ?)""",
            (
                other_source,
                project_id,
                f"projects/{project_id}/originals/{other_source}/source.csv",
                _DIGEST,
                now,
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="current conversion attempt"):
            connection.execute(
                """INSERT INTO artifacts(
                       id, project_id, source_id, job_id, kind, stored_rel_path,
                       size_bytes, sha256, state, owns_file, attempt_fencing_token, created_at
                   ) VALUES (?, ?, ?, ?, 'typed_parquet', ?, 1, ?, 'publishing', 1, 1, ?)""",
                (
                    new_ulid(),
                    project_id,
                    other_source,
                    job.id,
                    f"projects/{project_id}/artifacts/typed/{new_ulid()}/data.parquet",
                    _DIGEST,
                    now,
                ),
            )
        other_project = new_ulid()
        other_project_source = new_ulid()
        connection.execute(
            """INSERT INTO projects(
                   id, name, description, name_key, status, created_at, updated_at
               ) VALUES (?, 'other fixture', NULL, ?, 'active', ?, ?)""",
            (other_project, f"other-{other_project}", now, now),
        )
        connection.execute(
            """INSERT INTO source_files(
                   id, project_id, original_name, stored_rel_path, size_bytes, sha256,
                   detected_format, imported_via, status, integrity_status, created_at
               ) VALUES (?, ?, 'other.csv', ?, 1, ?, 'csv', 'upload', 'stored', 'ok', ?)""",
            (
                other_project_source,
                other_project,
                f"projects/{other_project}/originals/{other_project_source}/source.csv",
                _DIGEST,
                now,
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="current conversion attempt"):
            connection.execute(
                """INSERT INTO artifacts(
                       id, project_id, source_id, job_id, kind, stored_rel_path,
                       size_bytes, sha256, state, owns_file, attempt_fencing_token, created_at
                   ) VALUES (?, ?, ?, ?, 'typed_parquet', ?, 1, ?, 'publishing', 1, 1, ?)""",
                (
                    new_ulid(),
                    other_project,
                    other_project_source,
                    job.id,
                    f"projects/{other_project}/artifacts/typed/{new_ulid()}/data.parquet",
                    _DIGEST,
                    now,
                ),
            )


def test_version_rejects_source_job_mismatch(database: Any, frozen_clock: Any) -> None:
    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    other_source = new_ulid()
    now = utc_timestamp(frozen_clock.now())
    with database.unit_of_work() as connection:
        connection.execute(
            """INSERT INTO source_files(
                   id, project_id, original_name, stored_rel_path, size_bytes, sha256,
                   detected_format, imported_via, status, integrity_status, created_at
               ) VALUES (?, ?, 'other.csv', ?, 1, ?, 'csv', 'upload', 'stored', 'ok', ?)""",
            (
                other_source,
                project_id,
                f"projects/{project_id}/originals/{other_source}/source.csv",
                _DIGEST,
                now,
            ),
        )
        dataset_id = str(job.payload["dataset_id"])
    workspace = Workspace(database.path.parent)
    repository = DatasetRepository()
    raw = _artifact(workspace, project_id, "raw_text_parquet")
    typed = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        repository,
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=now,
        artifacts=(raw, typed),
    )
    with database.unit_of_work() as connection:
        connection.execute(
            "UPDATE artifacts SET state = 'published' WHERE id IN (?, ?)",
            (raw["id"], typed["id"]),
        )
        with pytest.raises(sqlite3.IntegrityError, match="lineage or canonical artifacts"):
            connection.execute(
                """INSERT INTO dataset_versions(
                       id, project_id, dataset_id, source_id, job_id, version_number,
                       raw_text_artifact_id, parquet_artifact_id, source_sha256, row_count,
                       column_count, schema_json, conversion_manifest_json, created_at
                   ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 1, 1, '[]', '{}', ?)""",
                (
                    new_ulid(),
                    project_id,
                    dataset_id,
                    other_source,
                    job.id,
                    raw["id"],
                    typed["id"],
                    _DIGEST,
                    now,
                ),
            )
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0] == 0


@pytest.mark.parametrize("failure", ["wrong_kind", "missing_raw"])
def test_invalid_canonical_artifacts_cannot_publish_a_version(
    database: Any,
    workspace: Workspace,
    frozen_clock: Any,
    failure: str,
) -> None:
    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    repository = DatasetRepository()
    checked_at = utc_timestamp(frozen_clock.now())
    raw = _artifact(workspace, project_id, "raw_text_parquet")
    typed = _artifact(
        workspace,
        project_id,
        "raw_text_parquet" if failure == "wrong_kind" else "typed_parquet",
    )
    artifacts = (typed,) if failure == "missing_raw" else (raw, typed)
    _insert_pending(
        database,
        repository,
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=checked_at,
        artifacts=artifacts,
    )
    with pytest.raises((RuntimeError, sqlite3.IntegrityError)):
        with database.unit_of_work() as connection:
            _publish(
                connection,
                repository,
                project_id=project_id,
                source_id=source_id,
                job=job,
                worker_id="worker-old",
                checked_at=checked_at,
                raw_id=None if failure == "missing_raw" else raw["id"],
                typed_id=typed["id"],
            )
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0] == 0
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM artifacts WHERE state = 'published'"
            ).fetchone()[0]
            == 0
        )


def test_unpublished_typed_artifact_cannot_be_referenced_by_a_version(
    database: Any, workspace: Workspace, frozen_clock: Any
) -> None:
    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    repository = DatasetRepository()
    checked_at = utc_timestamp(frozen_clock.now())
    raw = _artifact(workspace, project_id, "raw_text_parquet")
    typed = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        repository,
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=checked_at,
        artifacts=(raw, typed),
    )
    with database.unit_of_work() as connection:
        connection.execute("UPDATE artifacts SET state = 'published' WHERE id = ?", (raw["id"],))
        dataset_id = str(job.payload["dataset_id"])
        with pytest.raises(sqlite3.IntegrityError, match="lineage or canonical artifacts"):
            connection.execute(
                """INSERT INTO dataset_versions(
                       id, project_id, dataset_id, source_id, job_id, version_number,
                       raw_text_artifact_id, parquet_artifact_id, source_sha256, row_count,
                       column_count, schema_json, conversion_manifest_json, created_at
                   ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 1, 1, '[]', '{}', ?)""",
                (
                    new_ulid(),
                    project_id,
                    dataset_id,
                    source_id,
                    job.id,
                    raw["id"],
                    typed["id"],
                    _DIGEST,
                    checked_at,
                ),
            )
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0] == 0


def test_cleanup_claim_fences_artifact_and_version_publication(
    database: Any, workspace: Workspace, frozen_clock: Any
) -> None:
    project_id, source_id, job, _jobs = _create_running_job(database, frozen_clock)
    repository = DatasetRepository()
    checked_at = utc_timestamp(frozen_clock.now())
    raw = _artifact(workspace, project_id, "raw_text_parquet")
    typed = _artifact(workspace, project_id, "typed_parquet")
    _insert_pending(
        database,
        repository,
        project_id=project_id,
        source_id=source_id,
        job=job,
        worker_id="worker-old",
        checked_at=checked_at,
        artifacts=(raw, typed),
    )
    with database.unit_of_work() as connection:
        connection.execute(
            "UPDATE artifacts SET cleanup_in_progress = 1 WHERE id = ?", (typed["id"],)
        )
    with pytest.raises(sqlite3.IntegrityError, match="cleanup has already claimed"):
        with database.unit_of_work() as connection:
            _publish(
                connection,
                repository,
                project_id=project_id,
                source_id=source_id,
                job=job,
                worker_id="worker-old",
                checked_at=checked_at,
                raw_id=raw["id"],
                typed_id=typed["id"],
            )
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0] == 0
        states = connection.execute(
            "SELECT state FROM artifacts WHERE job_id = ? ORDER BY id", (job.id,)
        ).fetchall()
        assert [row["state"] for row in states] == ["publishing", "publishing"]
