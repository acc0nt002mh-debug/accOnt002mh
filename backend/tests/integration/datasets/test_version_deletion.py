from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from app.core.clock import utc_timestamp
from app.core.ids import new_ulid
from app.datasets.models import ColumnSchema
from app.datasets.repository import DatasetRepository, PublicationAttemptLost, PublicationCancelled
from app.deletion.gc import canonical_path_key, safe_artifact_path, unlink_artifact_file
from app.jobs.worker import JobWorker
from app.main import create_app
from app.storage.locks import ProjectWriterLock
from app.storage.workspace import Workspace

_WRITE_HEADERS = {"Origin": "http://127.0.0.1:5173", "X-XADB-Client": "web"}


def _create_project(client: TestClient, name: str) -> str:
    response = client.post(
        "/api/v1/projects",
        headers={**_WRITE_HEADERS, "Idempotency-Key": f"deletion-project-{name}"},
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_dataset(client: TestClient, project_id: str, name: str) -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=_WRITE_HEADERS,
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _upload(client: TestClient, project_id: str, filename: str, content: bytes) -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=_WRITE_HEADERS,
        files={"file": (filename, content, "application/octet-stream")},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _convert(
    client: TestClient,
    app: Any,
    *,
    project_id: str,
    dataset_id: str,
    source_id: str,
    key: str,
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
        headers={**_WRITE_HEADERS, "Idempotency-Key": key},
        json={},
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    worker = JobWorker(
        app.state.job_service,
        {"source_conversion": app.state.dataset_service.handle_conversion},
        worker_id=f"deletion-test-{key}",
        lease_seconds=10,
    )
    assert worker.run_once()
    job = client.get(f"/api/v1/projects/{project_id}/jobs/{job_id}")
    assert job.status_code == 200, job.text
    assert job.json()["state"] == "succeeded", job.text
    return job.json()


def _version(
    client: TestClient,
    app: Any,
    *,
    project_id: str,
    dataset_id: str,
    data: bytes,
    key: str,
    filename: str = "synthetic.csv",
) -> tuple[str, str, str]:
    source_id = _upload(client, project_id, filename, data)
    job = _convert(
        client,
        app,
        project_id=project_id,
        dataset_id=dataset_id,
        source_id=source_id,
        key=key,
    )
    return source_id, job["id"], job["result"]["dataset_version_id"]


def _new_app(tmp_path: Path, settings_factory: Any) -> Any:
    return create_app(settings_factory(workspace_dir=tmp_path / "workspace"))


def _deletion_routes(project_id: str, dataset_id: str, version_id: str) -> tuple[str, str]:
    base = f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/{version_id}"
    return f"{base}/deletion-preview", f"/api/v1/projects/{project_id}/deletion-operations"


def _create_preview(
    client: TestClient, project_id: str, dataset_id: str, version_id: str
) -> dict[str, Any]:
    preview_path, _ = _deletion_routes(project_id, dataset_id, version_id)
    response = client.post(
        preview_path,
        headers=_WRITE_HEADERS,
        json={"dataset_id": dataset_id, "version_id": version_id},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _confirm(client: TestClient, project_id: str, preview: dict[str, Any]) -> Any:
    return client.post(
        f"/api/v1/projects/{project_id}/deletion-operations/{preview['preview_id']}/confirm",
        headers=_WRITE_HEADERS,
        json={
            "preview_id": preview["preview_id"],
            "impact_digest": preview["impact_digest"],
            "explicit_confirmation": True,
        },
    )


def _insert_live_version_authorization(
    app: Any,
    connection: sqlite3.Connection,
    *,
    operation_id: str,
    project_id: str,
    dataset_id: str,
    version_id: str,
) -> tuple[dict[str, Any], tuple[tuple[str, str], ...]]:
    service = app.state.deletion_service
    closure = service.repository.impact_closure(
        connection,
        project_id=project_id,
        dataset_id=dataset_id,
        version_id=version_id,
    )
    assert closure is not None
    rows = service._authorization_rows(closure)
    from app.storage.sqlite import deletion_authorization

    with deletion_authorization(connection, operation_id):
        connection.executemany(
            """INSERT INTO deletion_authorization_closure(
                   operation_id, project_id, target_type, target_id,
                   dataset_id, entity_type, entity_id
               ) VALUES (?, ?, 'dataset_version', ?, ?, ?, ?)""",
            tuple(
                (operation_id, project_id, version_id, dataset_id, entity_type, entity_id)
                for entity_type, entity_id in rows
            ),
        )
        connection.executemany(
            """INSERT INTO deletion_authorized_entities(
                   operation_id, project_id, entity_type, entity_id
               ) VALUES (?, ?, ?, ?)""",
            tuple(
                (operation_id, project_id, entity_type, entity_id)
                for entity_type, entity_id in rows
            ),
        )
    return closure, rows


def _protected_delete_statements(
    project_id: str,
    closure: dict[str, Any],
) -> tuple[tuple[str, tuple[Any, ...]], ...]:
    statements: list[tuple[str, tuple[Any, ...]]] = [
        (
            "DELETE FROM dataset_versions WHERE project_id = ? AND id = ?",
            (project_id, str(closure["version_id"])),
        )
    ]
    statements.extend(
        (
            "DELETE FROM dataset_profiles WHERE project_id = ? AND id = ?",
            (project_id, profile_id),
        )
        for profile_id in closure["profile_ids"]
    )
    statements.extend(
        (
            "DELETE FROM dataset_intelligence_contexts WHERE project_id = ? AND id = ?",
            (project_id, context_id),
        )
        for context_id in closure["context_ids"]
    )
    statements.extend(
        ("DELETE FROM artifacts WHERE project_id = ? AND id = ?", (project_id, artifact_id))
        for artifact_id in closure["delete_artifact_ids"]
    )
    if closure["delete_job"]:
        job_id = str(closure["job_id"])
        statements.extend(
            ("DELETE FROM job_events WHERE job_id = ? AND event_id = ?", (job_id, event_id))
            for event_id in closure["event_ids"]
        )
        statements.append(
            ("DELETE FROM jobs WHERE project_id = ? AND id = ?", (project_id, job_id))
        )
    return tuple(statements)


def test_sql_deletion_authorization_is_live_scoped_and_not_reusable(
    tmp_path: Path, settings_factory: Any
) -> None:
    class _RollbackProbe(Exception):
        pass

    app = _new_app(tmp_path, settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Live authorization")
        dataset_id = _create_dataset(client, project_id, "Authorization Dataset")
        _source_id, _job_id, version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0001,target\n",
            key="live-auth-target",
        )
        _sibling_source, _sibling_job, sibling_version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0002,sibling\n",
            key="live-auth-sibling",
        )
        preview = _create_preview(client, project_id, dataset_id, version_id)
        confirmed = _confirm(client, project_id, preview)
        assert confirmed.status_code == 202, confirmed.text
        operation_id = str(confirmed.json()["operation_id"])
        with app.state.database.connection() as connection:
            initial_closure = app.state.deletion_service.repository.impact_closure(
                connection,
                project_id=project_id,
                dataset_id=dataset_id,
                version_id=version_id,
            )
            assert initial_closure is not None
            unauthorized_statements = _protected_delete_statements(project_id, initial_closure)
            sibling_artifact_id = str(
                connection.execute(
                    "SELECT parquet_artifact_id FROM dataset_versions WHERE id = ?",
                    (sibling_version_id,),
                ).fetchone()[0]
            )
            sibling_profile_id = str(
                connection.execute(
                    "SELECT id FROM dataset_profiles WHERE dataset_version_id = ?",
                    (sibling_version_id,),
                ).fetchone()[0]
            )
            artifact_paths = tuple(
                str(row[0])
                for row in connection.execute(
                    "SELECT stored_rel_path FROM artifacts WHERE job_id = ?",
                    (initial_closure["job_id"],),
                ).fetchall()
            )

        from app.storage.sqlite import deletion_authorization

        # Merely having the operation ID in connection context is insufficient;
        # every protected table rejects an entity with no persisted authorization.
        with app.state.database.unit_of_work() as connection:
            with deletion_authorization(connection, operation_id):
                for statement, params in unauthorized_statements:
                    with pytest.raises(
                        sqlite3.IntegrityError, match="deletion requires scoped authorization"
                    ):
                        connection.execute(statement, params)
                with pytest.raises(
                    sqlite3.IntegrityError, match="deletion requires scoped authorization"
                ):
                    connection.execute(
                        "DELETE FROM dataset_versions WHERE project_id = ? AND id = ?",
                        (project_id, sibling_version_id),
                    )
                with pytest.raises(
                    sqlite3.IntegrityError, match="deletion requires scoped authorization"
                ):
                    connection.execute(
                        "DELETE FROM artifacts WHERE project_id = ? AND id = ?",
                        (project_id, sibling_artifact_id),
                    )

        # A valid closure and authorization can delete while protecting. Roll back
        # deliberately and prove metadata and the corresponding file remain aligned.
        with pytest.raises(_RollbackProbe):
            with app.state.database.unit_of_work() as connection:
                closure, _rows = _insert_live_version_authorization(
                    app,
                    connection,
                    operation_id=operation_id,
                    project_id=project_id,
                    dataset_id=dataset_id,
                    version_id=version_id,
                )
                profile_id = str(closure["profile_ids"][0])
                with deletion_authorization(connection, operation_id):
                    cursor = connection.execute(
                        "DELETE FROM dataset_profiles WHERE project_id = ? AND id = ?",
                        (project_id, profile_id),
                    )
                assert cursor.rowcount == 1
                raise _RollbackProbe()

        with app.state.database.connection() as connection:
            assert (
                connection.execute(
                    "SELECT 1 FROM dataset_profiles WHERE dataset_version_id = ?", (version_id,)
                ).fetchone()
                is not None
            )
            assert connection.execute(
                "SELECT COUNT(*) FROM artifacts WHERE job_id = ?",
                (initial_closure["job_id"],),
            ).fetchone()[0] == len(artifact_paths)
        assert all(app.state.workspace.resolve_relative(path).is_file() for path in artifact_paths)

        # Commit a valid complete authorization. Deletion still requires the
        # operation-bound scope barrier to remain active for all six row types.
        with app.state.database.unit_of_work() as connection:
            closure, _rows = _insert_live_version_authorization(
                app,
                connection,
                operation_id=operation_id,
                project_id=project_id,
                dataset_id=dataset_id,
                version_id=version_id,
            )
        with pytest.raises(_RollbackProbe):
            with app.state.database.unit_of_work() as connection:
                connection.execute(
                    "UPDATE deletion_scope_barriers SET active = 0 WHERE operation_id = ?",
                    (operation_id,),
                )
                with deletion_authorization(connection, operation_id):
                    for statement, params in _protected_delete_statements(project_id, closure):
                        with pytest.raises(
                            sqlite3.IntegrityError,
                            match="requires scoped authorization",
                        ):
                            connection.execute(statement, params)
                raise _RollbackProbe()

        # Unrelated sibling rows remain outside the immutable authorization scope.
        with app.state.database.unit_of_work() as connection:
            with deletion_authorization(connection, operation_id):
                with pytest.raises(
                    sqlite3.IntegrityError, match="deletion requires scoped authorization"
                ):
                    connection.execute(
                        "DELETE FROM dataset_versions WHERE project_id = ? AND id = ?",
                        (project_id, sibling_version_id),
                    )
                with pytest.raises(
                    sqlite3.IntegrityError, match="deletion requires scoped authorization"
                ):
                    connection.execute(
                        "DELETE FROM artifacts WHERE project_id = ? AND id = ?",
                        (project_id, sibling_artifact_id),
                    )
                with pytest.raises(
                    sqlite3.IntegrityError, match="deletion requires scoped authorization"
                ):
                    connection.execute(
                        "DELETE FROM dataset_profiles WHERE project_id = ? AND id = ?",
                        (project_id, sibling_profile_id),
                    )

        # S-7: no state transition is allowed while persisted authorizations remain.
        for terminal_state in ("cleanup_pending", "cleanup_failed", "completed"):
            completed_at = "2026-12-14T00:00:00.000000Z" if terminal_state == "completed" else None
            with app.state.database.unit_of_work() as connection:
                with pytest.raises(
                    sqlite3.IntegrityError,
                    match="authorizations must be consumed before leaving protecting",
                ):
                    connection.execute(
                        "UPDATE deletion_operations SET state = ?, completed_at = ? WHERE id = ?",
                        (terminal_state, completed_at, operation_id),
                    )
                assert (
                    connection.execute(
                        "SELECT state FROM deletion_operations WHERE id = ?", (operation_id,)
                    ).fetchone()[0]
                    == "protecting"
                )

        # Persisted authorization and closure identities remain immutable.
        with app.state.database.unit_of_work() as connection:
            with deletion_authorization(connection, operation_id):
                with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                    connection.execute(
                        "UPDATE deletion_authorized_entities SET entity_id = ? "
                        "WHERE operation_id = ? AND entity_type = 'dataset_profile'",
                        (sibling_profile_id, operation_id),
                    )
            with pytest.raises(sqlite3.IntegrityError, match="closure is immutable"):
                connection.execute(
                    "UPDATE deletion_authorization_closure SET entity_id = ? "
                    "WHERE operation_id = ?",
                    (sibling_profile_id, operation_id),
                )
            with deletion_authorization(connection, operation_id):
                with pytest.raises(
                    sqlite3.IntegrityError, match="outside the immutable target closure"
                ):
                    connection.execute(
                        """INSERT INTO deletion_authorized_entities(
                               operation_id, project_id, entity_type, entity_id
                           ) VALUES (?, ?, 'dataset_profile', ?)""",
                        (operation_id, project_id, sibling_profile_id),
                    )

        # S-8: after authorization consumption, the target Version must still be
        # removed before the operation can transition out of protecting.
        with app.state.database.unit_of_work() as connection:
            with deletion_authorization(connection, operation_id):
                connection.execute(
                    "DELETE FROM deletion_authorized_entities WHERE operation_id = ?",
                    (operation_id,),
                )
        with app.state.database.unit_of_work() as connection:
            with pytest.raises(
                sqlite3.IntegrityError,
                match="target Dataset Version must be deleted before leaving protecting",
            ):
                connection.execute(
                    "UPDATE deletion_operations SET state = 'cleanup_pending' WHERE id = ?",
                    (operation_id,),
                )
        with app.state.database.connection() as connection:
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM deletion_authorized_entities WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()[0]
                == 0
            )
            assert (
                connection.execute(
                    "SELECT 1 FROM dataset_versions WHERE id = ?", (version_id,)
                ).fetchone()
                is not None
            )
            assert (
                connection.execute(
                    "SELECT state FROM deletion_operations WHERE id = ?", (operation_id,)
                ).fetchone()[0]
                == "protecting"
            )

        # S-9: exercise the normal path on a fresh protected Version. It consumes
        # auth, deletes the Version, retires the barrier, then transitions.
        _positive_source, _positive_job, positive_version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0003,positive-transition\n",
            key="live-auth-positive-transition",
        )
        positive_preview = _create_preview(client, project_id, dataset_id, positive_version_id)
        positive_confirmed = _confirm(client, project_id, positive_preview)
        assert positive_confirmed.status_code == 202, positive_confirmed.text
        positive_operation_id = str(positive_confirmed.json()["operation_id"])
        app.state.deletion_service._remove_records(positive_operation_id, project_id)
        with app.state.database.connection() as connection:
            assert (
                connection.execute(
                    "SELECT 1 FROM dataset_versions WHERE id = ?", (positive_version_id,)
                ).fetchone()
                is None
            )
            assert (
                connection.execute(
                    "SELECT state FROM deletion_operations WHERE id = ?", (positive_operation_id,)
                ).fetchone()[0]
                == "cleanup_pending"
            )
            assert (
                connection.execute(
                    "SELECT active FROM deletion_scope_barriers WHERE operation_id = ?",
                    (positive_operation_id,),
                ).fetchone()[0]
                == 0
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM deletion_authorized_entities WHERE operation_id = ?",
                    (positive_operation_id,),
                ).fetchone()[0]
                == 0
            )
        with app.state.database.connection() as connection:
            assert (
                connection.execute(
                    "SELECT state FROM deletion_operations WHERE id = ?", (operation_id,)
                ).fetchone()[0]
                == "protecting"
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM dataset_versions WHERE id = ?",
                    (sibling_version_id,),
                ).fetchone()[0]
                == 1
            )
            assert (
                connection.execute(
                    "SELECT state FROM deletion_operations WHERE id = ?", (positive_operation_id,)
                ).fetchone()[0]
                == "cleanup_pending"
            )
            assert connection.execute(
                "SELECT COUNT(*) FROM artifacts WHERE job_id = ?",
                (initial_closure["job_id"],),
            ).fetchone()[0] == len(artifact_paths)
        assert all(app.state.workspace.resolve_relative(path).is_file() for path in artifact_paths)


def test_protecting_transition_requires_retired_scope_barrier(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = _new_app(tmp_path, settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Barrier retirement")
        dataset_id = _create_dataset(client, project_id, "Barrier retirement Dataset")
        _source_id, _job_id, version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0001,barrier\n",
            key="active-barrier-transition-guard",
        )
        preview = _create_preview(client, project_id, dataset_id, version_id)
        confirmed = _confirm(client, project_id, preview)
        assert confirmed.status_code == 202, confirmed.text
        operation_id = str(confirmed.json()["operation_id"])

        with app.state.database.unit_of_work() as connection:
            closure, _rows = _insert_live_version_authorization(
                app,
                connection,
                operation_id=operation_id,
                project_id=project_id,
                dataset_id=dataset_id,
                version_id=version_id,
            )
            from app.storage.sqlite import deletion_authorization

            with deletion_authorization(connection, operation_id):
                for profile_id in closure["profile_ids"]:
                    connection.execute(
                        "DELETE FROM dataset_profiles WHERE project_id = ? AND id = ?",
                        (project_id, profile_id),
                    )
                for context_id in closure["context_ids"]:
                    connection.execute(
                        "DELETE FROM dataset_intelligence_contexts WHERE project_id = ? AND id = ?",
                        (project_id, context_id),
                    )
                connection.execute(
                    "DELETE FROM dataset_versions WHERE project_id = ? AND id = ?",
                    (project_id, version_id),
                )
                for artifact_id in closure["delete_artifact_ids"]:
                    connection.execute(
                        "DELETE FROM artifacts WHERE project_id = ? AND id = ?",
                        (project_id, artifact_id),
                    )
                if closure["delete_job"]:
                    for event_id in closure["event_ids"]:
                        connection.execute(
                            "DELETE FROM job_events WHERE event_id = ? AND job_id = ?",
                            (event_id, closure["job_id"]),
                        )
                    connection.execute(
                        "DELETE FROM jobs WHERE project_id = ? AND id = ?",
                        (project_id, closure["job_id"]),
                    )
                connection.execute(
                    "DELETE FROM deletion_authorized_entities WHERE operation_id = ?",
                    (operation_id,),
                )

        with app.state.database.unit_of_work() as connection:
            with pytest.raises(
                sqlite3.IntegrityError,
                match="deletion scope barrier must be retired before leaving protecting",
            ):
                connection.execute(
                    "UPDATE deletion_operations SET state = 'cleanup_pending' WHERE id = ?",
                    (operation_id,),
                )
            assert (
                connection.execute(
                    "SELECT state FROM deletion_operations WHERE id = ?", (operation_id,)
                ).fetchone()[0]
                == "protecting"
            )
            assert (
                connection.execute(
                    "SELECT active FROM deletion_scope_barriers WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()[0]
                == 1
            )
            connection.execute(
                "UPDATE deletion_scope_barriers SET active = 0 WHERE operation_id = ?",
                (operation_id,),
            )
            connection.execute(
                "UPDATE deletion_operations SET state = 'cleanup_pending' WHERE id = ?",
                (operation_id,),
            )
            assert (
                connection.execute(
                    "SELECT state FROM deletion_operations WHERE id = ?", (operation_id,)
                ).fetchone()[0]
                == "cleanup_pending"
            )


def _insert_orphan_gc_task(
    connection: sqlite3.Connection, project_id: str, relative_path: str
) -> str:
    operation_id = new_ulid()
    task_id = new_ulid()
    now = "2026-12-14T00:00:00.000000Z"
    connection.execute(
        """INSERT INTO deletion_operations(
               id, project_id, target_type, target_id, dataset_id, target_job_id,
               state, impact_digest, impact_json, expires_at, created_at
           ) VALUES (?, ?, 'artifact_gc', ?, NULL, NULL, 'cleanup_pending', ?, '{}', ?, ?)""",
        (operation_id, project_id, project_id, hashlib.sha256(b"gc-test").hexdigest(), now, now),
    )
    connection.execute(
        """INSERT INTO deletion_file_tasks(
               id, operation_id, project_id, task_kind, stored_rel_path,
               canonical_path_key, state, created_at, updated_at
           ) VALUES (?, ?, ?, 'orphan_artifact', ?, ?, 'pending', ?, ?)""",
        (
            task_id,
            operation_id,
            project_id,
            relative_path,
            canonical_path_key(relative_path),
            now,
            now,
        ),
    )
    return task_id


def test_version_deletion_preserves_other_lineage_and_recovers_under_project_lock(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = _new_app(tmp_path, settings_factory)
    first_content = b"id,value\n0001,first\n"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Deletion primary")
        dataset_id = _create_dataset(client, project_id, "Primary Dataset")
        source_id, job_id, version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=first_content,
            key="primary-v1",
        )
        _source_v2, _job_v2, version_2_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0002,second\n",
            key="primary-v2",
        )
        sibling_dataset_id = _create_dataset(client, project_id, "Sibling Dataset")
        _sibling_source, _sibling_job, sibling_version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=sibling_dataset_id,
            data=b"id,value\n0003,sibling\n",
            key="sibling-v1",
        )
        other_project = _create_project(client, "Deletion isolated project")
        other_dataset_id = _create_dataset(client, other_project, "Other Project Dataset")
        _other_source, _other_job, other_version_id = _version(
            client,
            app,
            project_id=other_project,
            dataset_id=other_dataset_id,
            data=b"id,value\n0004,other\n",
            key="other-v1",
        )

        with app.state.database.connection() as connection:
            source_path = str(
                connection.execute(
                    "SELECT stored_rel_path FROM source_files WHERE id = ?", (source_id,)
                ).fetchone()[0]
            )
            artifact_paths = tuple(
                str(row[0])
                for row in connection.execute(
                    """SELECT stored_rel_path FROM artifacts
                       WHERE id IN (
                           SELECT raw_text_artifact_id FROM dataset_versions WHERE id = ?
                           UNION SELECT parquet_artifact_id FROM dataset_versions WHERE id = ?
                       ) ORDER BY stored_rel_path""",
                    (version_id, version_id),
                ).fetchall()
            )
            event_count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM job_events WHERE job_id = ?", (job_id,)
                ).fetchone()[0]
            )
        original_path = app.state.workspace.resolve_relative(source_path)
        assert original_path.read_bytes() == first_content
        assert len(artifact_paths) == 2

        wrong_project_preview = client.post(
            f"/api/v1/projects/{other_project}/datasets/{dataset_id}/versions/{version_id}/deletion-preview",
            headers=_WRITE_HEADERS,
            json={"dataset_id": dataset_id, "version_id": version_id},
        )
        assert wrong_project_preview.status_code == 404
        wrong_dataset_preview = client.post(
            f"/api/v1/projects/{project_id}/datasets/{sibling_dataset_id}/versions/{version_id}/deletion-preview",
            headers=_WRITE_HEADERS,
            json={"dataset_id": sibling_dataset_id, "version_id": version_id},
        )
        assert wrong_dataset_preview.status_code == 404
        deletion_lookup_path = (
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/"
            f"{version_id}/deletion-operation"
        )
        wrong_project_lookup = client.get(
            f"/api/v1/projects/{other_project}/datasets/{dataset_id}/versions/"
            f"{version_id}/deletion-operation"
        )
        wrong_dataset_lookup = client.get(
            f"/api/v1/projects/{project_id}/datasets/{sibling_dataset_id}/versions/"
            f"{version_id}/deletion-operation"
        )
        assert wrong_project_lookup.status_code == wrong_dataset_lookup.status_code == 404
        assert wrong_project_lookup.json()["code"] == wrong_dataset_lookup.json()["code"]
        assert wrong_project_lookup.json()["detail"] == wrong_dataset_lookup.json()["detail"]

        preview = _create_preview(client, project_id, dataset_id, version_id)
        impact = preview["impact"]
        assert impact["jobs"] == 1
        assert impact["job_events"] == event_count
        assert impact["profiles"] == impact["contexts"] == 1
        assert impact["artifacts"] == impact["owned_files"] == 2
        assert impact["shared_artifacts_preserved"] == 0
        assert "stored_rel_path" not in str(preview)
        assert first_content.decode() not in str(preview)

        with app.state.database.unit_of_work() as connection:
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute("DELETE FROM dataset_versions WHERE id = ?", (version_id,))
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "DELETE FROM dataset_profiles WHERE dataset_version_id = ?", (version_id,)
                )

        confirmed = _confirm(client, project_id, preview)
        assert confirmed.status_code == 202, confirmed.text
        repeated = _confirm(client, project_id, preview)
        assert repeated.status_code == 202
        assert repeated.json()["operation_id"] == confirmed.json()["operation_id"]
        assert repeated.json()["state"] == "protecting"
        target_operation = client.get(deletion_lookup_path)
        assert target_operation.status_code == 200
        assert target_operation.json()["operation_id"] == preview["preview_id"]
        assert target_operation.json()["state"] == "protecting"

        with app.state.database.connection() as connection:
            sibling_artifact_id = str(
                connection.execute(
                    "SELECT parquet_artifact_id FROM dataset_versions WHERE id = ?",
                    (sibling_version_id,),
                ).fetchone()[0]
            )
        from app.storage.sqlite import deletion_authorization

        unauthorized_entities = (
            ("dataset_version", sibling_version_id),
            ("job", _sibling_job),
            ("artifact", sibling_artifact_id),
            ("source_file", _sibling_source),
            ("dataset", sibling_dataset_id),
            ("project", other_project),
            ("audit_event", "1"),
        )
        for entity_type, entity_id in unauthorized_entities:
            with pytest.raises(sqlite3.IntegrityError):
                with app.state.database.unit_of_work() as connection:
                    with deletion_authorization(connection, preview["preview_id"]):
                        connection.execute(
                            """INSERT INTO deletion_authorized_entities(
                                   operation_id, project_id, entity_type, entity_id
                               ) VALUES (?, ?, ?, ?)""",
                            (preview["preview_id"], project_id, entity_type, entity_id),
                        )

        events = client.get(
            f"/api/v1/projects/{project_id}/deletion-operations/{preview['preview_id']}/events",
            headers={"Last-Event-ID": "0"},
        )
        assert events.status_code == 200
        event_ids = [event["event_id"] for event in events.json()["events"]]
        assert event_ids == sorted(set(event_ids))
        assert events.json()["snapshot"]["last_event_id"] >= max(event_ids)

        with app.state.database.connection() as connection:
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "UPDATE jobs SET fencing_token = fencing_token + 1 WHERE id = ?", (job_id,)
                )
            assert (
                connection.execute(
                    "SELECT 1 FROM dataset_versions WHERE id = ?", (version_id,)
                ).fetchone()
                is not None
            )

        writer_lock = ProjectWriterLock(app.state.workspace.project_writer_lock_path(project_id))
        assert writer_lock.try_acquire()
        try:
            app.state.deletion_service.process_pending()
            with app.state.database.connection() as connection:
                assert (
                    connection.execute(
                        "SELECT 1 FROM dataset_versions WHERE id = ?", (version_id,)
                    ).fetchone()
                    is not None
                )
        finally:
            writer_lock.release()

        app.state.deletion_service.process_pending()
        operation = client.get(
            f"/api/v1/projects/{project_id}/deletion-operations/{preview['preview_id']}"
        )
        assert operation.status_code == 200
        assert operation.json()["state"] == "completed"
        assert operation.json()["files_pending"] == 0
        assert operation.json()["files_cleaned"] == 2
        recovered_operation = client.get(deletion_lookup_path)
        assert recovered_operation.status_code == 200
        assert recovered_operation.json()["state"] == "completed"
        assert all(
            not app.state.workspace.resolve_relative(path).exists() for path in artifact_paths
        )
        assert original_path.read_bytes() == first_content
        assert client.get(f"/api/v1/projects/{project_id}/sources/{source_id}").status_code == 200
        assert (
            client.get(
                f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/{version_id}"
            ).status_code
            == 404
        )
        versions = client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions")
        assert versions.status_code == 200
        assert [item["id"] for item in versions.json()] == [version_2_id]
        assert (
            client.get(
                f"/api/v1/projects/{project_id}/datasets/{sibling_dataset_id}/versions/{sibling_version_id}"
            ).status_code
            == 200
        )
        assert (
            client.get(
                f"/api/v1/projects/{other_project}/datasets/{other_dataset_id}/versions/{other_version_id}"
            ).status_code
            == 200
        )

        with app.state.database.connection() as connection:
            closure_rows = connection.execute(
                """SELECT project_id, target_type, target_id, dataset_id, entity_type, entity_id
                   FROM deletion_authorization_closure WHERE operation_id = ?""",
                (preview["preview_id"],),
            ).fetchall()
            assert closure_rows
            assert all(
                row["project_id"] == project_id
                and row["target_type"] == "dataset_version"
                and row["target_id"] == version_id
                and row["dataset_id"] == dataset_id
                for row in closure_rows
            )
            assert (
                connection.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone() is None
            )
            assert (
                connection.execute(
                    "SELECT 1 FROM job_events WHERE job_id = ?", (job_id,)
                ).fetchone()
                is None
            )
            assert (
                connection.execute(
                    "SELECT 1 FROM dataset_profiles WHERE dataset_version_id = ?", (version_id,)
                ).fetchone()
                is None
            )
            assert (
                connection.execute(
                    "SELECT 1 FROM dataset_intelligence_contexts WHERE dataset_version_id = ?",
                    (version_id,),
                ).fetchone()
                is None
            )
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
            chain = app.state.audit_service.verify_chain(connection)
            assert chain.ok
            deletion_audit = connection.execute(
                "SELECT details FROM audit_events WHERE action = 'dataset_version.deleted'"
            ).fetchone()
            assert deletion_audit is not None
            details = json.loads(deletion_audit[0])
            assert set(details) == {"deletion_operation_id", "counts"}
            assert "path" not in str(details).lower()
            assert "sha256" not in str(details).lower()

        _new_source, _new_job, version_3_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0005,third\n",
            key="primary-v3-after-delete",
        )
        history = client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions")
        assert [item["version_number"] for item in history.json()] == [3, 2]
        assert history.json()[0]["id"] == version_3_id


def test_version_deletion_scope_excludes_orphans_and_periodic_sweep_uses_durable_gc_tasks(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = _new_app(tmp_path, settings_factory)
    from datetime import UTC, datetime, timedelta

    class ControlledClock:
        def __init__(self) -> None:
            self.value = datetime(2026, 12, 14, tzinfo=UTC)

        def now(self) -> datetime:
            return self.value

        def advance(self, delta: timedelta) -> None:
            self.value += delta

    clock = ControlledClock()
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        app.state.deletion_service.clock = clock
        project_id = _create_project(client, "Orphan sweep")
        dataset_id = _create_dataset(client, project_id, "Orphan Dataset")
        _source_id, _job_id, version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0001,orphan-check\n",
            key="orphan-check",
        )
        preview = _create_preview(client, project_id, dataset_id, version_id)
        orphan_id = new_ulid()
        orphan_path = (
            app.state.workspace.artifacts_dir(project_id, "typed_parquet", orphan_id)
            / "data.parquet"
        )
        orphan_path.parent.mkdir(parents=True)
        orphan_path.write_bytes(b"synthetic orphan artifact")

        confirmed = _confirm(client, project_id, preview)
        assert confirmed.status_code == 202

        app.state.workspace.recovery_hold_path.write_text(
            "synthetic recovery marker", encoding="utf-8"
        )
        app.state.deletion_service._next_orphan_sweep_at = 0.0
        app.state.deletion_service.process_pending()
        assert orphan_path.exists()
        with app.state.database.connection() as connection:
            assert (
                connection.execute(
                    "SELECT 1 FROM deletion_operations WHERE target_type = 'artifact_gc'"
                ).fetchone()
                is None
            )
        app.state.workspace.recovery_hold_path.unlink()

        writer_lock = ProjectWriterLock(app.state.workspace.project_writer_lock_path(project_id))
        assert writer_lock.try_acquire()
        try:
            app.state.deletion_service._next_orphan_sweep_at = 0.0
            app.state.deletion_service.process_pending()
            with app.state.database.connection() as connection:
                assert (
                    connection.execute(
                        "SELECT 1 FROM deletion_operations WHERE target_type = 'artifact_gc'"
                    ).fetchone()
                    is None
                )
        finally:
            writer_lock.release()

        app.state.deletion_service._next_orphan_sweep_at = 0.0
        app.state.deletion_service.process_pending()
        assert orphan_path.exists()
        with app.state.database.connection() as connection:
            version_task_paths = {
                str(row[0])
                for row in connection.execute(
                    "SELECT stored_rel_path FROM deletion_file_tasks WHERE operation_id = ?",
                    (preview["preview_id"],),
                ).fetchall()
            }
            assert app.state.workspace.relative_path(orphan_path) not in version_task_paths
            operation = connection.execute(
                "SELECT id, state FROM deletion_operations WHERE target_type = 'artifact_gc'"
            ).fetchone()
            assert operation is not None
            assert operation["state"] == "cleanup_pending"
            task = connection.execute(
                "SELECT state, stored_rel_path, created_at FROM deletion_file_tasks "
                "WHERE operation_id = ?",
                (operation["id"],),
            ).fetchone()
            assert task["state"] == "pending"
            assert task["stored_rel_path"] == app.state.workspace.relative_path(orphan_path)
            assert task["created_at"] == "2026-12-14T00:00:00.000000Z"
        later_orphan_id = new_ulid()
        later_orphan_path = (
            app.state.workspace.artifacts_dir(project_id, "typed_parquet", later_orphan_id)
            / "data.parquet"
        )
        later_orphan_path.parent.mkdir(parents=True)
        later_orphan_path.write_bytes(b"synthetic later orphan")
        clock.advance(timedelta(days=7))
        app.state.deletion_service._next_orphan_sweep_at = 0.0
        app.state.deletion_service.process_pending()
        assert orphan_path.exists()
        assert later_orphan_path.exists()
        with app.state.database.connection() as connection:
            task = connection.execute(
                "SELECT state, failure_code FROM deletion_file_tasks WHERE operation_id = ?",
                (operation["id"],),
            ).fetchone()
            operation_state = connection.execute(
                "SELECT state, failure_code FROM deletion_operations WHERE id = ?",
                (operation["id"],),
            ).fetchone()
            assert tuple(task) == ("failed", "ORPHAN_REVIEW_REQUIRED")
            assert tuple(operation_state) == ("cleanup_failed", "ORPHAN_REVIEW_REQUIRED")
            later_task = connection.execute(
                """SELECT t.state, t.stored_rel_path FROM deletion_file_tasks AS t
                   JOIN deletion_operations AS o ON o.id = t.operation_id
                   WHERE o.target_type = 'artifact_gc'
                     AND t.stored_rel_path = ?""",
                (app.state.workspace.relative_path(later_orphan_path),),
            ).fetchone()
            assert tuple(later_task) == (
                "pending",
                app.state.workspace.relative_path(later_orphan_path),
            )
        app.state.deletion_service._next_orphan_sweep_at = 0.0
        app.state.deletion_service.process_pending()
        assert orphan_path.exists()
        assert later_orphan_path.exists()
        with app.state.database.connection() as connection:
            task = connection.execute(
                "SELECT state, failure_code FROM deletion_file_tasks WHERE operation_id = ?",
                (operation["id"],),
            ).fetchone()
            assert tuple(task) == ("failed", "ORPHAN_REVIEW_REQUIRED")


def test_deleting_highest_version_keeps_sequence_after_database_reopen(
    tmp_path: Path, settings_factory: Any
) -> None:
    workspace_path = tmp_path / "reopened-workspace"
    app = create_app(settings_factory(workspace_dir=workspace_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Version sequence")
        dataset_id = _create_dataset(client, project_id, "Sequence Dataset")
        version_ids = [
            _version(
                client,
                app,
                project_id=project_id,
                dataset_id=dataset_id,
                data=f"id,value\n{number:04d},synthetic-{number}\n".encode(),
                key=f"sequence-v{number}",
            )[2]
            for number in (1, 2, 3)
        ]
        preview = _create_preview(client, project_id, dataset_id, version_ids[2])
        assert _confirm(client, project_id, preview).status_code == 202
        app.state.deletion_service.process_pending()
        assert (
            app.state.deletion_service.get_operation(project_id, preview["preview_id"]).state
            == "completed"
        )
        with app.state.database.unit_of_work() as connection:
            sequence = connection.execute(
                "SELECT last_version_number FROM dataset_version_sequences "
                "WHERE project_id = ? AND dataset_id = ?",
                (project_id, dataset_id),
            )
            assert sequence.fetchone()[0] == 3
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "UPDATE dataset_version_sequences SET last_version_number = 2 "
                    "WHERE project_id = ? AND dataset_id = ?",
                    (project_id, dataset_id),
                )
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "DELETE FROM dataset_version_sequences WHERE project_id = ? AND dataset_id = ?",
                    (project_id, dataset_id),
                )

    reopened = create_app(settings_factory(workspace_dir=workspace_path))
    with TestClient(reopened, base_url="http://127.0.0.1:8000") as client:
        _source_id, _job_id, version_4_id = _version(
            client,
            reopened,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0004,synthetic-4\n",
            key="sequence-v4-after-reopen",
        )
        versions = client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions")
        assert versions.status_code == 200
        assert [entry["version_number"] for entry in versions.json()] == [4, 2, 1]
        assert versions.json()[0]["id"] == version_4_id


def test_record_removal_sql_failure_rolls_back_closure_and_can_be_retried(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = _new_app(tmp_path, settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Rollback deletion")
        dataset_id = _create_dataset(client, project_id, "Rollback Dataset")
        _source_id, _job_id, version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0001,rollback\n",
            key="rollback-v1",
        )
        preview = _create_preview(client, project_id, dataset_id, version_id)
        assert _confirm(client, project_id, preview).status_code == 202
        with app.state.database.unit_of_work() as connection:
            connection.execute(
                """CREATE TRIGGER fail_synthetic_profile_delete
                   BEFORE DELETE ON dataset_profiles
                   BEGIN SELECT RAISE(ABORT, 'synthetic failure injection'); END"""
            )

        with pytest.raises(sqlite3.IntegrityError, match="synthetic failure injection"):
            app.state.deletion_service.process_pending()

        with app.state.database.connection() as connection:
            operation = connection.execute(
                "SELECT state FROM deletion_operations WHERE id = ?", (preview["preview_id"],)
            ).fetchone()
            assert operation[0] == "protecting"
            assert (
                connection.execute(
                    "SELECT 1 FROM dataset_versions WHERE id = ?", (version_id,)
                ).fetchone()
                is not None
            )
            assert (
                connection.execute(
                    "SELECT 1 FROM dataset_profiles WHERE dataset_version_id = ?", (version_id,)
                ).fetchone()
                is not None
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM deletion_authorization_closure WHERE operation_id = ?",
                    (preview["preview_id"],),
                ).fetchone()[0]
                == 0
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM deletion_authorized_entities WHERE operation_id = ?",
                    (preview["preview_id"],),
                ).fetchone()[0]
                == 0
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM deletion_file_tasks WHERE operation_id = ?",
                    (preview["preview_id"],),
                ).fetchone()[0]
                == 0
            )

        with app.state.database.unit_of_work() as connection:
            connection.execute("DROP TRIGGER fail_synthetic_profile_delete")
        app.state.deletion_service.process_pending()
        assert (
            app.state.deletion_service.get_operation(project_id, preview["preview_id"]).state
            == "completed"
        )


def test_unlinking_path_rejects_new_and_updated_references_but_allows_chunk_cleanup(
    tmp_path: Path, settings_factory: Any
) -> None:
    from app.ingestion.resumable_repository import UploadSessionRepository

    app = _new_app(tmp_path, settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Path guards")
        dataset_id = _create_dataset(client, project_id, "Path Guard Dataset")
        source_id, _job_id, _version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0001,path-guard\n",
            key="path-guards-v1",
        )
        queued = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
            headers={**_WRITE_HEADERS, "Idempotency-Key": "pending-artifact-path-guard"},
            json={},
        )
        assert queued.status_code == 202
        active_job = app.state.job_service.claim_next("path-guard-worker", lease_seconds=600)
        assert active_job is not None and active_job.id == queued.json()["id"]
        target_id = new_ulid()
        target_path = f"projects/{project_id}/artifacts/typed_parquet/{target_id}/data.parquet"
        case_variant_path = target_path.swapcase()
        with app.state.database.unit_of_work() as connection:
            task_id = _insert_orphan_gc_task(connection, project_id, target_path)
            connection.execute(
                "UPDATE deletion_file_tasks SET state = 'unlinking' WHERE id = ?", (task_id,)
            )
            with pytest.raises(sqlite3.IntegrityError, match="cleanup is in progress"):
                connection.execute(
                    "UPDATE source_files SET stored_rel_path = ? WHERE id = ?",
                    (case_variant_path, source_id),
                )
            with pytest.raises(sqlite3.IntegrityError, match="cleanup is in progress"):
                connection.execute(
                    """INSERT INTO source_files(
                           id, project_id, original_name, stored_rel_path, size_bytes,
                           sha256, detected_format, imported_via, status, created_at
                       ) VALUES (?, ?, 'synthetic-ref.csv', ?, 1, ?,
                                 'csv', 'upload', 'stored', ?)""",
                    (
                        new_ulid(),
                        project_id,
                        case_variant_path,
                        hashlib.sha256(b"synthetic source reference").hexdigest(),
                        "2026-12-14T00:00:00.000000Z",
                    ),
                )

            pending_artifact_id = new_ulid()
            pending_path = (
                f"projects/{project_id}/artifacts/typed_parquet/{pending_artifact_id}/data.parquet"
            )
            connection.execute(
                """INSERT INTO artifacts(
                       id, project_id, source_id, job_id, kind, stored_rel_path,
                       size_bytes, sha256, state, owns_file, attempt_fencing_token, created_at
                   ) VALUES (?, ?, ?, ?, 'typed_parquet', ?, 1, ?, 'publishing', 1, ?, ?)""",
                (
                    pending_artifact_id,
                    project_id,
                    source_id,
                    active_job.id,
                    pending_path,
                    hashlib.sha256(b"pending artifact").hexdigest(),
                    active_job.fencing_token,
                    "2026-12-14T00:00:00.000000Z",
                ),
            )
            with pytest.raises(sqlite3.IntegrityError, match="cleanup is in progress"):
                connection.execute(
                    "UPDATE artifacts SET stored_rel_path = ? WHERE id = ?",
                    (case_variant_path, pending_artifact_id),
                )
            with pytest.raises(sqlite3.IntegrityError, match="cleanup is in progress"):
                connection.execute(
                    """INSERT INTO artifacts(
                           id, project_id, source_id, job_id, kind, stored_rel_path,
                           size_bytes, sha256, state, owns_file, attempt_fencing_token, created_at
                       ) VALUES (?, ?, ?, ?, 'typed_parquet', ?, 1, ?, 'publishing', 1, ?, ?)""",
                    (
                        new_ulid(),
                        project_id,
                        source_id,
                        active_job.id,
                        case_variant_path,
                        hashlib.sha256(b"concurrent artifact reference").hexdigest(),
                        active_job.fencing_token,
                        "2026-12-14T00:00:00.000000Z",
                    ),
                )

            session_id = new_ulid()
            UploadSessionRepository().insert(
                connection,
                session_id=session_id,
                project_id=project_id,
                source_id=source_id,
                original_name="synthetic.csv",
                expected_size_bytes=1,
                expected_sha256=None,
                chunk_size_bytes=1,
                chunk_count=1,
                idempotency_key="synthetic-path-guard-session",
                idempotency_path=f"/api/v1/projects/{project_id}/uploads",
                request_hash=hashlib.sha256(b"request").hexdigest(),
                idempotency_expires_at="2026-12-15T00:00:00.000000Z",
                expires_at="2026-12-15T00:00:00.000000Z",
                created_at="2026-12-14T00:00:00.000000Z",
            )
            UploadSessionRepository().insert_chunk(
                connection,
                project_id=project_id,
                session_id=session_id,
                chunk_index=0,
                size_bytes=1,
                sha256=hashlib.sha256(b"x").hexdigest(),
                stored_rel_path=f"projects/{project_id}/staging/{session_id}/chunk.part",
                created_at="2026-12-14T00:00:00.000000Z",
            )
            with pytest.raises(sqlite3.IntegrityError, match="cleanup is in progress"):
                connection.execute(
                    "UPDATE upload_chunks SET stored_rel_path = ? WHERE session_id = ?",
                    (case_variant_path, session_id),
                )
            # Existing resumable-upload cleanup clears chunk paths and remains permitted.
            connection.execute(
                "UPDATE upload_chunks SET stored_rel_path = NULL WHERE session_id = ?",
                (session_id,),
            )
        assert app.state.job_service.cancel(project_id, active_job.id).state == "cancel_requested"
        assert app.state.job_service.finish_cancelled(
            active_job.id, "path-guard-worker", active_job.fencing_token
        )


def test_orphan_sweep_skips_project_with_queued_job(tmp_path: Path, settings_factory: Any) -> None:
    app = _new_app(tmp_path, settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Queued writer")
        dataset_id = _create_dataset(client, project_id, "Queued Dataset")
        source_id = _upload(client, project_id, "queued.csv", b"id,value\n0001,queued\n")
        orphan_id = new_ulid()
        orphan_path = (
            app.state.workspace.artifacts_dir(project_id, "typed_parquet", orphan_id)
            / "data.parquet"
        )
        orphan_path.parent.mkdir(parents=True)
        orphan_path.write_bytes(b"synthetic orphan while writer is active")
        queued = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
            headers={**_WRITE_HEADERS, "Idempotency-Key": "queued-orphan-sweep-test"},
            json={},
        )
        assert queued.status_code == 202
        app.state.deletion_service._next_orphan_sweep_at = 0.0
        app.state.deletion_service._sweep_orphan_artifacts()
        with app.state.database.connection() as connection:
            assert (
                connection.execute(
                    "SELECT 1 FROM deletion_operations WHERE target_type = 'artifact_gc'"
                ).fetchone()
                is None
            )
        assert orphan_path.exists()
        assert app.state.job_service.cancel(project_id, queued.json()["id"]).state == "cancelled"


def test_active_job_is_cancelled_fenced_and_cannot_publish_after_deletion_barrier(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = _new_app(tmp_path, settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Active writer")
        dataset_id = _create_dataset(client, project_id, "Active Dataset")
        source_id = _upload(client, project_id, "active.csv", b"id,value\n0001,active\n")
        queued = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
            headers={**_WRITE_HEADERS, "Idempotency-Key": "active-deletion-job"},
            json={},
        )
        assert queued.status_code == 202
        worker_id = "synthetic-active-worker"
        job = app.state.job_service.claim_next(worker_id, lease_seconds=600)
        assert job is not None and job.id == queued.json()["id"]
        now = utc_timestamp(app.state.job_service.clock.now())
        with app.state.database.connection() as connection:
            source_sha = str(
                connection.execute(
                    "SELECT sha256 FROM source_files WHERE id = ?", (source_id,)
                ).fetchone()[0]
            )

        repository = DatasetRepository()
        artifacts: list[dict[str, Any]] = []
        for kind in ("raw_text_parquet", "typed_parquet"):
            artifact_id = new_ulid()
            content = f"synthetic {kind}".encode("ascii")
            path = app.state.workspace.artifacts_dir(project_id, kind, artifact_id) / "data.parquet"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            artifacts.append(
                {
                    "id": artifact_id,
                    "kind": kind,
                    "stored_rel_path": app.state.workspace.relative_path(path),
                    "size_bytes": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "owns_file": True,
                }
            )
        checked_at = utc_timestamp(app.state.job_service.clock.now())
        with app.state.database.unit_of_work() as connection:
            repository.insert_pending_artifacts(
                connection,
                project_id=project_id,
                source_id=source_id,
                job_id=job.id,
                worker_id=worker_id,
                fencing_token=job.fencing_token,
                checked_at=checked_at,
                artifacts=tuple(artifacts),
                created_at=checked_at,
            )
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
        version_id = new_ulid()
        with app.state.database.unit_of_work() as connection:
            repository.publish_version(
                connection,
                project_id=project_id,
                source_id=source_id,
                job_id=job.id,
                worker_id=worker_id,
                fencing_token=job.fencing_token,
                checked_at=checked_at,
                dataset_id=dataset_id,
                version_id=version_id,
                raw_artifact_id=artifacts[0]["id"],
                parquet_artifact_id=artifacts[1]["id"],
                source_sha256=source_sha,
                row_count=1,
                schema=(column,),
                manifest={"synthetic": True},
                profile_id=new_ulid(),
                profile={"synthetic": True},
                context_id=new_ulid(),
                context={"privacy": {"raw_values_included": False}},
                created_at=now,
            )

        sibling_job = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
            headers={**_WRITE_HEADERS, "Idempotency-Key": "sibling-deletion-job"},
            json={},
        )
        assert sibling_job.status_code == 202

        preview = _create_preview(client, project_id, dataset_id, version_id)
        assert preview["impact"]["job_events"] >= 4
        confirmed = _confirm(client, project_id, preview)
        assert confirmed.status_code == 202
        assert app.state.job_service.is_cancel_requested(job.id, job.fencing_token)
        assert app.state.job_service.claim_next("other-synthetic-worker") is None
        blocked_job = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
            headers={**_WRITE_HEADERS, "Idempotency-Key": "blocked-deletion-job"},
            json={},
        )
        assert blocked_job.status_code == 409

        from app.core.canonical_json import sha256 as canonical_sha256

        with pytest.raises(sqlite3.IntegrityError, match="Job creation is blocked"):
            with app.state.database.unit_of_work() as connection:
                app.state.job_service.repository.create(
                    connection,
                    job_id=new_ulid(),
                    project_id=project_id,
                    source_id=source_id,
                    kind="source_conversion",
                    idempotency_key=None,
                    idempotency_path=None,
                    request_hash=canonical_sha256({"synthetic": True}),
                    idempotency_expires_at=None,
                    payload={"dataset_id": dataset_id, "source_id": source_id, "options": {}},
                    created_at=now,
                )

        stale_artifact = {
            "id": new_ulid(),
            "kind": "typed_parquet",
            "stored_rel_path": (
                f"projects/{project_id}/artifacts/typed_parquet/{new_ulid()}/data.parquet"
            ),
            "size_bytes": 1,
            "sha256": "a" * 64,
            "owns_file": True,
        }
        with pytest.raises(PublicationCancelled):
            with app.state.database.unit_of_work() as connection:
                repository.insert_pending_artifacts(
                    connection,
                    project_id=project_id,
                    source_id=source_id,
                    job_id=job.id,
                    worker_id=worker_id,
                    fencing_token=job.fencing_token,
                    checked_at=checked_at,
                    artifacts=(stale_artifact,),
                    created_at=checked_at,
                )

        app.state.deletion_service.process_pending()
        operation = app.state.deletion_service.get_operation(project_id, preview["preview_id"])
        assert operation.state == "completed"
        assert not app.state.job_service.heartbeat(job.id, worker_id, job.fencing_token)
        assert not app.state.job_service.complete(job.id, worker_id, job.fencing_token, {})
        with app.state.database.unit_of_work() as connection:
            with pytest.raises(PublicationAttemptLost):
                repository.publish_version(
                    connection,
                    project_id=project_id,
                    source_id=source_id,
                    job_id=job.id,
                    worker_id=worker_id,
                    fencing_token=job.fencing_token,
                    checked_at=checked_at,
                    dataset_id=dataset_id,
                    version_id=new_ulid(),
                    raw_artifact_id=None,
                    parquet_artifact_id=artifacts[1]["id"],
                    source_sha256=source_sha,
                    row_count=1,
                    schema=(column,),
                    manifest={"synthetic": True},
                    profile_id=new_ulid(),
                    profile={},
                    context_id=new_ulid(),
                    context={},
                    created_at=checked_at,
                )
        assert (
            client.get(
                f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/{version_id}"
            ).status_code
            == 404
        )


def test_parquet_source_backed_artifact_is_non_owning_and_never_unlinked(
    tmp_path: Path, settings_factory: Any
) -> None:
    buffer = io.BytesIO()
    pq.write_table(pa.table({"id": [1, 2], "label": ["a", "b"]}), buffer)
    parquet_bytes = buffer.getvalue()
    app = _new_app(tmp_path, settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Non-owning Source artifact")
        dataset_id = _create_dataset(client, project_id, "Parquet Dataset")
        source_id, _job_id, version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=parquet_bytes,
            key="non-owning-parquet",
            filename="synthetic.parquet",
        )
        with app.state.database.connection() as connection:
            source_path = str(
                connection.execute(
                    "SELECT stored_rel_path FROM source_files WHERE id = ?", (source_id,)
                ).fetchone()[0]
            )
            artifact = connection.execute(
                """SELECT owns_file, stored_rel_path FROM artifacts WHERE id = (
                       SELECT parquet_artifact_id FROM dataset_versions WHERE id = ?
                   )""",
                (version_id,),
            ).fetchone()
            assert artifact["owns_file"] == 0
            assert artifact["stored_rel_path"] == source_path
        source_path_on_disk = app.state.workspace.resolve_relative(source_path)
        assert source_path_on_disk.read_bytes() == parquet_bytes

        preview = _create_preview(client, project_id, dataset_id, version_id)
        assert preview["impact"]["owned_files"] == 0
        assert preview["impact"]["shared_files_preserved"] == 1
        confirmed = _confirm(client, project_id, preview)
        assert confirmed.status_code == 202
        app.state.deletion_service.process_pending()
        assert source_path_on_disk.read_bytes() == parquet_bytes
        with app.state.database.connection() as connection:
            assert connection.execute(
                "SELECT 1 FROM source_files WHERE id = ?", (source_id,)
            ).fetchone()
            assert (
                connection.execute(
                    """SELECT 1 FROM artifacts WHERE id = (
                       SELECT parquet_artifact_id FROM dataset_versions WHERE id = ?
                   )""",
                    (version_id,),
                ).fetchone()
                is None
            )


def test_unlinking_crash_recovers_and_cleanup_failure_is_retryable(
    tmp_path: Path, settings_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _new_app(tmp_path, settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Cleanup recovery")
        dataset_id = _create_dataset(client, project_id, "Recovery Dataset")
        _source_id, _job_id, version_id = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id,
            data=b"id,value\n0001,recovery\n",
            key="cleanup-recovery",
        )
        preview = _create_preview(client, project_id, dataset_id, version_id)
        assert _confirm(client, project_id, preview).status_code == 202

        from app.deletion import service as deletion_module
        from app.deletion.gc import unlink_artifact_file as real_unlink

        original_unlink = deletion_module.unlink_artifact_file
        crashed = False

        def unlink_then_interrupt(*args: Any) -> None:
            nonlocal crashed
            real_unlink(*args)
            if not crashed:
                crashed = True
                raise KeyboardInterrupt

        monkeypatch.setattr(deletion_module, "unlink_artifact_file", unlink_then_interrupt)
        with pytest.raises(KeyboardInterrupt):
            app.state.deletion_service.process_pending()
        with app.state.database.connection() as connection:
            interrupted = connection.execute(
                "SELECT COUNT(*) FROM deletion_file_tasks "
                "WHERE operation_id = ? AND state = 'unlinking'",
                (preview["preview_id"],),
            ).fetchone()[0]
            assert interrupted == 1

        monkeypatch.setattr(deletion_module, "unlink_artifact_file", original_unlink)
        app.state.deletion_service.process_pending()
        status = app.state.deletion_service.get_operation(project_id, preview["preview_id"])
        assert status.state == "completed"

        dataset_id_2 = _create_dataset(client, project_id, "Retry Dataset")
        _source_id_2, _job_id_2, version_id_2 = _version(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_id_2,
            data=b"id,value\n0002,retry\n",
            key="cleanup-retry",
        )
        preview_2 = _create_preview(client, project_id, dataset_id_2, version_id_2)
        assert _confirm(client, project_id, preview_2).status_code == 202
        busy = PermissionError(13, "synthetic sharing violation")
        busy.winerror = 32  # type: ignore[attr-defined]
        monkeypatch.setattr(
            deletion_module, "unlink_artifact_file", lambda *_args: (_ for _ in ()).throw(busy)
        )
        app.state.deletion_service.process_pending()
        failed = app.state.deletion_service.get_operation(project_id, preview_2["preview_id"])
        assert failed.state == "cleanup_failed"
        assert failed.failure_code == "FILE_CLEANUP_RETRYABLE"
        assert failed.files_pending > 0
        if os.name == "nt":
            with app.state.database.connection() as connection:
                assert (
                    connection.execute(
                        "SELECT failure_code FROM deletion_file_tasks "
                        "WHERE operation_id = ? AND state = 'failed' LIMIT 1",
                        (preview_2["preview_id"],),
                    ).fetchone()[0]
                    == "FILE_BUSY"
                )
        monkeypatch.setattr(deletion_module, "unlink_artifact_file", original_unlink)
        retried = app.state.deletion_service.retry_cleanup(project_id, preview_2["preview_id"])
        assert retried.state == "cleanup_pending"
        app.state.deletion_service.process_pending()
        assert (
            app.state.deletion_service.get_operation(project_id, preview_2["preview_id"]).state
            == "completed"
        )


def test_gc_rejects_traversal_and_symlink_escape_and_dangling_links(
    tmp_path: Path,
) -> None:
    workspace = Workspace(tmp_path / "safe-workspace")
    workspace.ensure_layout()
    project_id = new_ulid()
    artifact_id = new_ulid()
    invalid = f"projects/{project_id}/artifacts/typed_parquet/../outside/data.parquet"
    with pytest.raises(ValueError):
        safe_artifact_path(workspace, project_id, invalid)

    project_artifacts = workspace.project_dir(project_id) / "artifacts"
    project_artifacts.parent.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        project_artifacts.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"The host does not allow synthetic symlink creation: {type(error).__name__}")
    relative = f"projects/{project_id}/artifacts/typed_parquet/{artifact_id}/data.parquet"
    with pytest.raises(ValueError):
        safe_artifact_path(workspace, project_id, relative)
    second_project_id = new_ulid()
    dangling_artifact_id = new_ulid()
    dangling_path = (
        workspace.artifacts_dir(second_project_id, "typed_parquet", dangling_artifact_id)
        / "data.parquet"
    )
    dangling_path.parent.mkdir(parents=True)
    dangling_relative = workspace.relative_path(dangling_path)
    try:
        dangling_path.symlink_to(tmp_path / "missing-target.parquet")
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"The host does not allow synthetic symlink creation: {type(error).__name__}")
    with pytest.raises(ValueError):
        unlink_artifact_file(workspace, second_project_id, dangling_relative)
