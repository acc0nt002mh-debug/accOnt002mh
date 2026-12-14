from __future__ import annotations

import asyncio
import hashlib
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.jobs.worker import JobWorker
from app.main import create_app

WRITE_HEADERS = {"Origin": "http://127.0.0.1:5173", "X-XADB-Client": "web"}


def _project(client: TestClient, key: str, name: str) -> str:
    response = client.post(
        "/api/v1/projects",
        headers={**WRITE_HEADERS, "Idempotency-Key": key},
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _session(client: TestClient, project_id: str, data: bytes, key: str = "resumable-key"):
    return client.post(
        f"/api/v1/projects/{project_id}/upload-sessions",
        headers={**WRITE_HEADERS, "Idempotency-Key": key},
        json={
            "original_name": "synthetic.csv",
            "expected_size_bytes": len(data),
            "expected_sha256": hashlib.sha256(data).hexdigest(),
        },
    )


def _put_chunk(client: TestClient, project_id: str, session_id: str, data: bytes):
    return client.put(
        f"/api/v1/projects/{project_id}/upload-sessions/{session_id}/chunks/0",
        headers={
            **WRITE_HEADERS,
            "Content-Type": "application/octet-stream",
            "X-Chunk-SHA256": hashlib.sha256(data).hexdigest(),
        },
        content=data,
    )


def test_resumable_upload_persists_verified_source_and_is_project_scoped(
    tmp_path: Path, settings_factory: Any
) -> None:
    workspace = tmp_path / "isolated-workspace"
    app = create_app(settings_factory(workspace_dir=workspace, minimum_free_disk_bytes=0))
    data = b"id,value\n0001,synthetic\n"
    digest = hashlib.sha256(data).hexdigest()

    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_a = _project(client, "upload-project-a", "Upload Project A")
        project_b = _project(client, "upload-project-b", "Upload Project B")

        created = _session(client, project_a, data)
        assert created.status_code == 201, created.text
        session = created.json()
        replay = _session(client, project_a, data)
        assert replay.status_code == 201
        assert replay.headers["idempotent-replay"] == "true"
        assert replay.json()["id"] == session["id"]

        mismatch = client.post(
            f"/api/v1/projects/{project_a}/upload-sessions",
            headers={**WRITE_HEADERS, "Idempotency-Key": "resumable-key"},
            json={"original_name": "other.csv", "expected_size_bytes": len(data)},
        )
        assert mismatch.status_code == 422
        assert mismatch.json()["code"] == "IDEMPOTENCY_KEY_REUSED"

        hidden = client.get(f"/api/v1/projects/{project_b}/upload-sessions/{session['id']}")
        assert hidden.status_code == 404

        missing = client.post(
            f"/api/v1/projects/{project_a}/upload-sessions/{session['id']}/finalize",
            headers=WRITE_HEADERS,
        )
        assert missing.status_code == 409
        assert missing.json()["code"] == "UPLOAD_CHUNKS_MISSING"

        bad_chunk = client.put(
            f"/api/v1/projects/{project_a}/upload-sessions/{session['id']}/chunks/0",
            headers={**WRITE_HEADERS, "X-Chunk-SHA256": "0" * 64},
            content=data,
        )
        assert bad_chunk.status_code == 422
        assert bad_chunk.json()["code"] == "UPLOAD_CHUNK_CHECKSUM_MISMATCH"

        accepted = _put_chunk(client, project_a, session["id"], data)
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["received_bytes"] == len(data)
        identical_retry = _put_chunk(client, project_a, session["id"], data)
        assert identical_retry.status_code == 200
        assert identical_retry.json()["received_bytes"] == len(data)

        conflicting_data = b"x" * len(data)
        conflict = _put_chunk(client, project_a, session["id"], conflicting_data)
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "UPLOAD_CHUNK_CONFLICT"

        accepted_job = client.post(
            f"/api/v1/projects/{project_a}/upload-sessions/{session['id']}/finalize",
            headers=WRITE_HEADERS,
        )
        assert accepted_job.status_code == 202, accepted_job.text
        job_id = accepted_job.json()["id"]
        worker = JobWorker(
            app.state.job_service,
            {"source_upload": app.state.upload_session_service.handle_upload_job},
            worker_id="test-source-upload-worker",
            lease_seconds=5,
        )
        assert worker.run_once()

        job = client.get(f"/api/v1/projects/{project_a}/jobs/{job_id}")
        assert job.status_code == 200
        session_after = client.get(
            f"/api/v1/projects/{project_a}/upload-sessions/{session['id']}"
        ).json()
        assert session_after["state"] == "completed"
        assert session_after["received_bytes"] == len(data)
        assert job.json()["state"] == "succeeded", (
            f"job_state={job.json()['state']} error_code={job.json()['error_code']} "
            f"session_state={session_after['state']}"
        )
        source_id = job.json()["result"]["source_id"]
        source = client.get(f"/api/v1/projects/{project_a}/sources/{source_id}")
        assert source.status_code == 200
        assert source.json()["status"] == "stored"
        assert source.json()["size_bytes"] == len(data)
        assert source.json()["sha256"] == digest
        with app.state.database.connection() as connection:
            stored_rel_path = connection.execute(
                "SELECT stored_rel_path FROM source_files WHERE project_id = ? AND id = ?",
                (project_a, source_id),
            ).fetchone()["stored_rel_path"]
        assert stored_rel_path.startswith(f"projects/{project_a}/originals/")
        artifact = workspace / Path(stored_rel_path)
        assert artifact.read_bytes() == data

        list_a = client.get(f"/api/v1/projects/{project_a}/sources")
        list_b = client.get(f"/api/v1/projects/{project_b}/sources")
        assert [item["id"] for item in list_a.json()["items"]] == [source_id]
        assert list_b.json()["items"] == []
        wrong_project_detail = client.get(f"/api/v1/projects/{project_b}/sources/{source_id}")
        assert wrong_project_detail.status_code == 404
        assert wrong_project_detail.json()["code"] == "SOURCE_NOT_FOUND"


def test_active_session_and_chunks_survive_application_restart(
    tmp_path: Path, settings_factory: Any
) -> None:
    workspace = tmp_path / "restart-workspace"
    settings: Settings = settings_factory(workspace_dir=workspace, minimum_free_disk_bytes=0)
    data = b"id,value\n0002,restart\n"
    first_app = create_app(settings)
    with TestClient(
        first_app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False
    ) as client:
        project_id = _project(client, "restart-project", "Restart Upload Project")
        created = _session(client, project_id, data, key="restart-session")
        assert created.status_code == 201, created.text
        session_id = created.json()["id"]
        assert _put_chunk(client, project_id, session_id, data).status_code == 200

    second_app = create_app(settings)
    with TestClient(
        second_app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False
    ) as client:
        recovered = client.get(f"/api/v1/projects/{project_id}/upload-sessions/{session_id}")
        assert recovered.status_code == 200
        assert recovered.json()["state"] == "active"
        assert recovered.json()["received_bytes"] == len(data)
        assert _put_chunk(client, project_id, session_id, data).status_code == 200
        accepted = client.post(
            f"/api/v1/projects/{project_id}/upload-sessions/{session_id}/finalize",
            headers=WRITE_HEADERS,
        )
        assert accepted.status_code == 202
        job_id = accepted.json()["id"]
        dead_attempt = second_app.state.job_service.claim_next("stopped-worker", lease_seconds=2)
        assert dead_attempt is not None and dead_attempt.id == job_id
        with second_app.state.database.unit_of_work() as connection:
            connection.execute(
                "UPDATE jobs SET lease_expires_at = ? WHERE id = ?",
                ("2000-01-01T00:00:00.000Z", job_id),
            )

    third_app = create_app(settings)
    with TestClient(
        third_app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False
    ) as client:
        upload_service = third_app.state.upload_session_service
        worker = JobWorker(
            third_app.state.job_service,
            {"source_upload": upload_service.handle_upload_job},
            worker_id="recovery-worker",
            lease_seconds=5,
        )
        assert worker.run_once()
        recovered_job = client.get(f"/api/v1/projects/{project_id}/jobs/{job_id}")
        assert recovered_job.json()["state"] == "succeeded"
        assert recovered_job.json()["attempt"] == 2
        recovered_session = client.get(
            f"/api/v1/projects/{project_id}/upload-sessions/{session_id}"
        )
        assert recovered_session.json()["state"] == "completed"


def test_cancelled_session_is_terminal_and_does_not_publish_source(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(
        settings_factory(workspace_dir=tmp_path / "cancel-workspace", minimum_free_disk_bytes=0)
    )
    data = b"id,value\n0003,cancel\n"
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_id = _project(client, "cancel-project", "Cancel Upload Project")
        created = _session(client, project_id, data, key="cancel-session")
        assert created.status_code == 201, created.text
        session = created.json()
        accepted = _put_chunk(client, project_id, session["id"], data)
        assert accepted.status_code == 200
        with app.state.database.connection() as connection:
            chunk_path = connection.execute(
                "SELECT stored_rel_path FROM upload_chunks WHERE session_id = ?",
                (session["id"],),
            ).fetchone()["stored_rel_path"]
        assert chunk_path is not None

        cancelled = client.post(
            f"/api/v1/projects/{project_id}/upload-sessions/{session['id']}/cancel",
            headers=WRITE_HEADERS,
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["state"] == "cancelled"
        assert not (app.state.workspace.root / Path(chunk_path)).exists()
        with app.state.database.connection() as connection:
            cleared_path = connection.execute(
                "SELECT stored_rel_path FROM upload_chunks WHERE session_id = ?",
                (session["id"],),
            ).fetchone()["stored_rel_path"]
        assert cleared_path is None
        assert (
            client.get(f"/api/v1/projects/{project_id}/sources/{session['source_id']}").json()[
                "status"
            ]
            == "failed"
        )
        listed = client.get(f"/api/v1/projects/{project_id}/sources").json()["items"]
        assert len(listed) == 1
        assert listed[0]["status"] == "failed"
        assert listed[0]["size_bytes"] is None


def test_disconnected_chunk_stream_removes_partial_file_and_can_retry(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(
        settings_factory(workspace_dir=tmp_path / "disconnect-workspace", minimum_free_disk_bytes=0)
    )
    data = b"id,value\n0004,retry\n"
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_id = _project(client, "disconnect-project", "Disconnect Upload Project")
        created = _session(client, project_id, data, key="disconnect-session")
        session_id = created.json()["id"]
        service = app.state.upload_session_service

        async def disconnected_body():
            yield b"partial"
            raise asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            asyncio.run(
                service.store_chunk(
                    project_id,
                    session_id,
                    0,
                    disconnected_body(),
                    chunk_sha256=hashlib.sha256(data).hexdigest(),
                    content_length=None,
                )
            )
        chunk_directory = app.state.workspace.staging_dir(project_id, session_id) / "chunks"
        assert list(chunk_directory.glob("*.part")) == []
        retry = _put_chunk(client, project_id, session_id, data)
        assert retry.status_code == 200
        assert retry.json()["received_bytes"] == len(data)


def test_resumable_source_upload_job_cooperatively_cancels_before_publication(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(
        settings_factory(
            workspace_dir=tmp_path / "worker-cancel-workspace", minimum_free_disk_bytes=0
        )
    )
    data = b"id,value\n0005,cancel-worker\n"
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_id = _project(client, "worker-cancel-project", "Worker Cancel Project")
        created = _session(client, project_id, data, key="worker-cancel-session")
        session = created.json()
        assert _put_chunk(client, project_id, session["id"], data).status_code == 200
        job = client.post(
            f"/api/v1/projects/{project_id}/upload-sessions/{session['id']}/finalize",
            headers=WRITE_HEADERS,
        ).json()

        def cancel_at_checkpoint(record: Any, context: Any) -> dict[str, Any]:
            app.state.job_service.cancel(project_id, record.id)
            return app.state.upload_session_service.handle_upload_job(record, context)

        worker = JobWorker(
            app.state.job_service,
            {"source_upload": cancel_at_checkpoint},
            worker_id="cancel-upload-worker",
            lease_seconds=5,
        )
        assert worker.run_once()
        state = client.get(f"/api/v1/projects/{project_id}/jobs/{job['id']}").json()
        assert state["state"] == "cancelled"
        session_state = client.get(
            f"/api/v1/projects/{project_id}/upload-sessions/{session['id']}"
        ).json()
        assert session_state["state"] == "cancelled"
        source = client.get(f"/api/v1/projects/{project_id}/sources/{session['source_id']}")
        assert source.status_code == 200
        assert source.json()["status"] == "failed"
        with app.state.database.connection() as connection:
            stored_path = connection.execute(
                "SELECT stored_rel_path FROM source_files WHERE project_id = ? AND id = ?",
                (project_id, session["source_id"]),
            ).fetchone()["stored_rel_path"]
        assert stored_path is None


def test_oversized_session_is_rejected_before_a_source_intent_is_created(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(
        settings_factory(
            workspace_dir=tmp_path / "oversized-workspace",
            max_source_file_bytes=8,
            minimum_free_disk_bytes=0,
        )
    )
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_id = _project(client, "oversized-project", "Oversized Project")
        rejected = client.post(
            f"/api/v1/projects/{project_id}/upload-sessions",
            headers={**WRITE_HEADERS, "Idempotency-Key": "too-large-session"},
            json={"original_name": "over.csv", "expected_size_bytes": 9},
        )
        assert rejected.status_code == 413
        assert rejected.json()["code"] == "PAYLOAD_TOO_LARGE"
        assert client.get(f"/api/v1/projects/{project_id}/sources").json()["items"] == []


def test_expired_upload_session_becomes_terminal_and_cleans_its_reservation(
    tmp_path: Path, settings_factory: Any, frozen_clock: Any
) -> None:
    app = create_app(
        settings_factory(workspace_dir=tmp_path / "expired-workspace", minimum_free_disk_bytes=0)
    )
    data = b"id,value\n0006,expired\n"
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        project_id = _project(client, "expired-project", "Expired Upload Project")
        app.state.upload_session_service.clock = frozen_clock
        created = _session(client, project_id, data, key="expired-session")
        session = created.json()
        frozen_clock.advance(timedelta(hours=25))
        app.state.upload_session_service.recover_expired()
        current = client.get(
            f"/api/v1/projects/{project_id}/upload-sessions/{session['id']}"
        ).json()
        assert current["state"] == "expired"
        source = client.get(f"/api/v1/projects/{project_id}/sources/{session['source_id']}")
        assert source.json()["status"] == "failed"
