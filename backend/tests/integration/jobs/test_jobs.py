from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient

from app.core.errors import DomainError
from app.core.ids import new_ulid
from app.jobs.models import JobErrorCategory, JobPhase, JobProgress, JobStage, ProgressUnit
from app.jobs.repository import JobRepository
from app.jobs.service import JobService
from app.jobs.worker import JobCancelled, JobWorker
from app.main import create_app

WRITE_HEADERS = {"Origin": "http://127.0.0.1:5173", "X-XADB-Client": "web"}


@pytest.fixture
def job_context(
    tmp_path: Path,
    settings_factory: Any,
) -> Any:
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    ) as client:
        project_response = client.post(
            "/api/v1/projects",
            headers={**WRITE_HEADERS, "Idempotency-Key": "project-key"},
            json={"name": "Job Project"},
        )
        assert project_response.status_code == 201, project_response.text
        project_id = project_response.json()["id"]
        upload = client.post(
            f"/api/v1/projects/{project_id}/sources",
            headers=WRITE_HEADERS,
            files={"file": ("synthetic.csv", b"id,value\n0001,synthetic\n", "text/csv")},
        )
        assert upload.status_code == 201, upload.text
        dataset = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=WRITE_HEADERS,
            json={"name": "Jobs Dataset"},
        )
        assert dataset.status_code == 201, dataset.text
        app.state.test_dataset_id = dataset.json()["id"]
        yield app, client, project_id, upload.json()["id"]


def _create_job(client: TestClient, project_id: str, source_id: str, key: str = "job-key"):
    datasets = client.get(f"/api/v1/projects/{project_id}/datasets").json()
    if not datasets:
        dataset = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=WRITE_HEADERS,
            json={"name": "Jobs Dataset"},
        )
        assert dataset.status_code == 201, dataset.text
        dataset_id = dataset.json()["id"]
    else:
        dataset_id = datasets[0]["id"]
    return client.post(
        f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
        headers={**WRITE_HEADERS, "Idempotency-Key": key},
        json={},
    )


def test_conversion_job_is_idempotent_project_scoped_and_cancellable(job_context: Any) -> None:
    _app, client, project_id, source_id = job_context
    accepted = _create_job(client, project_id, source_id)
    replay = _create_job(client, project_id, source_id)

    assert accepted.status_code == replay.status_code == 202
    assert accepted.json()["id"] == replay.json()["id"]
    assert replay.headers["idempotent-replay"] == "true"
    listed = client.get(f"/api/v1/projects/{project_id}/jobs")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == accepted.json()["id"]
    assert listed.json()["items"][0]["project_id"] == project_id
    job_id = accepted.json()["id"]
    assert accepted.json()["state"] == "queued"
    assert (
        accepted.json()["dataset_id"]
        == client.get(f"/api/v1/projects/{project_id}/datasets").json()[0]["id"]
    )
    assert accepted.json()["progress"] == {
        "stage": "queued",
        "completed": 0,
        "total": 0,
        "unit": "items",
    }

    detail = client.get(f"/api/v1/projects/{project_id}/jobs/{job_id}")
    assert detail.status_code == 200
    other_project = client.post(
        "/api/v1/projects",
        headers={**WRITE_HEADERS, "Idempotency-Key": "another-project"},
        json={"name": "Other Job Project"},
    ).json()["id"]
    hidden = client.get(f"/api/v1/projects/{other_project}/jobs/{job_id}")
    assert hidden.status_code == 404
    assert hidden.json()["code"] == "JOB_NOT_FOUND"

    cancelled = client.post(
        f"/api/v1/projects/{project_id}/jobs/{job_id}/cancel", headers=WRITE_HEADERS
    )
    assert cancelled.status_code == 202
    assert cancelled.json()["state"] == "cancelled"
    assert cancelled.json()["finished_at"] is not None


def test_conversion_job_cannot_cross_project_source_scope(job_context: Any) -> None:
    _app, client, project_id, source_id = job_context
    other_project = client.post(
        "/api/v1/projects",
        headers={**WRITE_HEADERS, "Idempotency-Key": "other-project-for-source"},
        json={"name": "Isolated Job Project"},
    ).json()["id"]

    response = _create_job(client, other_project, source_id, key="cross-project-job")
    assert response.status_code == 404
    assert response.json()["code"] == "SOURCE_NOT_FOUND"
    assert client.get(f"/api/v1/projects/{other_project}/jobs").json() == {
        "items": [],
        "limit": 50,
    }


def test_job_events_replay_and_reconcile_future_event_id(job_context: Any) -> None:
    _app, client, project_id, source_id = job_context
    job = _create_job(client, project_id, source_id).json()
    job_id = job["id"]
    client.post(f"/api/v1/projects/{project_id}/jobs/{job_id}/cancel", headers=WRITE_HEADERS)
    path = f"/api/v1/projects/{project_id}/jobs/{job_id}/events"

    replay = client.get(path, headers={"Last-Event-ID": "1"})
    assert replay.status_code == 200
    assert replay.headers["content-type"].startswith("text/event-stream")
    assert "id: 2\nevent: job.cancelled" in replay.text

    reconciled = client.get(path, headers={"Last-Event-ID": "99"})
    assert reconciled.status_code == 200
    assert "id: 2\nevent: snapshot" in reconciled.text
    assert job_id in reconciled.text

    invalid = client.get(path, headers={"Last-Event-ID": "-1"})
    assert invalid.status_code == 422
    assert invalid.headers["content-type"].startswith("application/problem+json")


def test_job_events_and_public_errors_never_store_raw_source_values(job_context: Any) -> None:
    app, client, project_id, source_id = job_context
    job = _create_job(client, project_id, source_id).json()
    client.post(f"/api/v1/projects/{project_id}/jobs/{job['id']}/cancel", headers=WRITE_HEADERS)
    event = client.get(
        f"/api/v1/projects/{project_id}/jobs/{job['id']}/events",
        headers={"Last-Event-ID": "0"},
    )
    assert "synthetic" not in event.text
    assert "synthetic.csv" not in event.text
    stored = app.state.job_service.get(project_id, job["id"])
    assert stored.payload == {
        "dataset_id": app.state.test_dataset_id,
        "source_id": source_id,
        "options": {"schema_policy": "raw_text_first", "malformed_record_policy": "fail"},
    }


def test_job_idempotency_mismatch_uses_same_path_scope(job_context: Any) -> None:
    app, _client, project_id, source_id = job_context
    service: JobService = app.state.job_service
    dataset_id = app.state.test_dataset_id
    path = f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions"
    service.create_conversion(
        project_id=project_id,
        dataset_id=dataset_id,
        source_id=source_id,
        idempotency_key="same-key",
        idempotency_path=path,
        options={"schema_policy": "raw_text_first"},
    )
    with pytest.raises(DomainError) as error:
        service.create_conversion(
            project_id=project_id,
            dataset_id=dataset_id,
            source_id=source_id,
            idempotency_key="same-key",
            idempotency_path=path,
            options={"schema_policy": "different"},
        )
    assert error.value.code == "IDEMPOTENCY_KEY_REUSED"
    assert error.value.status_code == 422


def test_worker_claims_with_fencing_and_coalesces_progress(
    job_context: Any, frozen_clock: Any
) -> None:
    app, client, project_id, source_id = job_context
    job = _create_job(client, project_id, source_id).json()
    service: JobService = app.state.job_service
    service.clock = frozen_clock
    first = service.claim_next("worker-a", lease_seconds=2)
    assert first is not None and first.id == job["id"]
    assert (first.state, first.attempt, first.fencing_token) == ("running", 1, 1)

    progress = JobProgress(stage="converting", completed=1, total=100, unit="rows")
    assert service.report_progress(first.id, "worker-a", first.fencing_token, progress)
    first_event_id = service.get(project_id, first.id).last_event_id
    assert service.report_progress(first.id, "worker-a", first.fencing_token, progress)
    assert service.get(project_id, first.id).last_event_id == first_event_id

    # report_progress renews the lease using the service default of 30 seconds.
    frozen_clock.advance(timedelta(seconds=31))
    second = service.claim_next("worker-b", lease_seconds=2)
    if second is None:
        with service.database.connection() as connection:
            row = connection.execute(
                "SELECT state, lease_expires_at FROM jobs WHERE id = ?", (first.id,)
            ).fetchone()
        pytest.fail(f"Expired lease was not reclaimed: now={frozen_clock.now()} row={dict(row)}")
    assert second.fencing_token == first.fencing_token + 1
    assert second.attempt == first.attempt + 1
    assert not service.report_progress(first.id, "worker-a", first.fencing_token, progress)
    assert not service.complete(
        first.id,
        "worker-a",
        first.fencing_token,
        {"row_count": 0},
    )


def test_expired_job_lease_recovers_through_a_fresh_service_instance(
    job_context: Any, frozen_clock: Any
) -> None:
    app, client, _project_id, _source_id = job_context
    job = _create_job(client, _project_id, _source_id).json()
    first_service: JobService = app.state.job_service
    first_service.clock = frozen_clock
    first = first_service.claim_next("worker-before-restart", lease_seconds=2)
    assert first is not None

    frozen_clock.advance(timedelta(seconds=3))
    recovered_service = JobService(app.state.database, clock=frozen_clock)
    recovered = recovered_service.claim_next("worker-after-restart", lease_seconds=2)

    assert recovered is not None
    assert recovered.id == job["id"]
    assert recovered.state == "running"
    assert recovered.attempt == 2
    assert recovered.fencing_token == first.fencing_token + 1
    assert recovered_service.get(_project_id, job["id"]).attempt == 2


def test_cancel_running_job_is_cooperative_and_worker_sanitizes_failures(
    job_context: Any, caplog: Any
) -> None:
    app, client, project_id, source_id = job_context
    job = _create_job(client, project_id, source_id).json()
    service: JobService = app.state.job_service

    def cancelled_handler(record: Any, _context: Any) -> dict[str, Any]:
        service.cancel(project_id, record.id)
        raise JobCancelled

    worker = JobWorker(
        service,
        {"source_conversion": cancelled_handler},
        worker_id="worker-cancel",
        lease_seconds=5,
    )
    assert worker.run_once()
    assert service.get(project_id, job["id"]).state == "cancelled"

    failed_job = _create_job(client, project_id, source_id, key="failure-key").json()

    def failing_handler(_record: Any, context: Any) -> dict[str, Any]:
        context.report_phase("raw_identity_verification")
        raise ValueError("private row value must not be logged")

    failing_worker = JobWorker(
        service,
        {"source_conversion": failing_handler},
        worker_id="worker-failure",
        lease_seconds=5,
    )
    assert failing_worker.run_once()
    failed = service.get(project_id, failed_job["id"])
    assert failed.state == "failed"
    assert failed.error_code == "INTERNAL_ERROR"
    assert failed.failure_stage == "raw_identity_verification"
    assert failed.error_category == "conversion"
    with service.database.connection() as connection:
        rows = connection.execute(
            "SELECT payload_json FROM job_events WHERE job_id = ?", (failed_job["id"],)
        ).fetchall()
    assert all("private row value" not in str(row["payload_json"]) for row in rows)
    assert "safe_stack_frames" in caplog.text
    assert "raw_identity_verification" in caplog.text
    assert "ValueError" in caplog.text
    assert "private row value" not in caplog.text


def test_successful_nonconversion_handler_wins_racing_cancel_request(job_context: Any) -> None:
    app, client, project_id, source_id = job_context
    service: JobService = app.state.job_service
    job_id = new_ulid()
    now = "2026-12-11T00:00:00Z"
    with app.state.database.unit_of_work() as connection:
        repository = JobRepository()
        repository.create(
            connection,
            job_id=job_id,
            project_id=project_id,
            source_id=source_id,
            kind="source_profile",
            idempotency_key=None,
            idempotency_path=None,
            request_hash="d" * 64,
            idempotency_expires_at=None,
            payload={},
            created_at=now,
        )
        repository.append_event(
            connection,
            job_id=job_id,
            event_type="job.queued",
            payload={"state": "queued", "stage": "queued"},
            created_at=now,
        )

    def published_handler(record: Any, _context: Any) -> dict[str, Any]:
        service.cancel(project_id, record.id)
        return {
            "dataset_id": "01M00000000000000000000000",
            "dataset_version_id": "01M00000000000000000000001",
            "row_count": 1,
        }

    worker = JobWorker(
        service,
        {"source_profile": published_handler},
        worker_id="publish-race",
        lease_seconds=5,
    )
    assert worker.run_once()
    assert service.get(project_id, job_id).state == "succeeded"


def test_concurrent_workers_claim_distinct_jobs(job_context: Any) -> None:
    app, client, project_id, source_id = job_context
    first = _create_job(client, project_id, source_id, key="claim-a").json()
    second = _create_job(client, project_id, source_id, key="claim-b").json()
    service: JobService = app.state.job_service
    with ThreadPoolExecutor(max_workers=2) as executor:
        claimed = list(
            executor.map(
                lambda owner: service.claim_next(owner, lease_seconds=10),
                ("worker-1", "worker-2"),
            )
        )
    assert all(item is not None for item in claimed)
    assert {item.id for item in claimed if item is not None} == {first["id"], second["id"]}


def test_concurrent_duplicate_create_returns_one_job(job_context: Any) -> None:
    app, _client, project_id, source_id = job_context
    service: JobService = app.state.job_service
    dataset_id = app.state.test_dataset_id
    path = f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions"

    def create(_: int) -> str:
        return service.create_conversion(
            project_id=project_id,
            dataset_id=dataset_id,
            source_id=source_id,
            idempotency_key="concurrent-create",
            idempotency_path=path,
            options={"schema_policy": "raw_text_first"},
        ).job.id

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(create, range(4)))
    assert len(set(results)) == 1


def test_job_repository_accepts_existing_event_shapes(job_context: Any) -> None:
    app, client, project_id, source_id = job_context
    job = _create_job(client, project_id, source_id).json()
    repository = JobRepository()
    now = job["created_at"]
    valid_events: list[tuple[str, dict[str, Any]]] = [
        ("job.queued", {"state": "queued", "stage": "queued"}),
        ("job.started", {"state": "running", "attempt": 1}),
        ("job.recovered", {"state": "running", "attempt": 2}),
        ("job.recovered", {"state": "cancel_requested", "attempt": 3}),
        (
            "job.progress",
            {
                "state": "running",
                "stage": "converting",
                "completed": 1,
                "total": 10,
                "unit": "rows",
            },
        ),
        (
            "job.progress",
            {"state": "running", "stage": "queued", "phase": "csv_sniffing"},
        ),
        ("job.cancel_requested", {"state": "cancel_requested"}),
        ("job.cancelled", {"state": "cancelled"}),
        ("job.succeeded", {"state": "succeeded"}),
        ("job.failed", {"state": "failed", "error_code": "INTERNAL_ERROR"}),
        (
            "job.failed",
            {
                "state": "failed",
                "error_code": "INTERNAL_ERROR",
                "failure_stage": "publication",
            },
        ),
        (
            "job.failed",
            {
                "state": "failed",
                "error_code": "INTERNAL_ERROR",
                "error_category": "conversion",
            },
        ),
        (
            "job.failed",
            {
                "state": "failed",
                "error_code": "INTERNAL_ERROR",
                "failure_stage": "publication",
                "error_category": "conversion",
            },
        ),
    ]
    valid_events.extend(
        (
            "job.progress",
            {
                "state": "running",
                "stage": stage,
                "completed": 0,
                "total": 0,
                "unit": unit,
            },
        )
        for stage in get_args(JobStage)
        for unit in get_args(ProgressUnit)
    )
    valid_events.extend(
        (
            "job.progress",
            {"state": "running", "stage": "queued", "phase": phase},
        )
        for phase in get_args(JobPhase)
    )
    valid_events.extend(
        (
            "job.failed",
            {"state": "failed", "error_code": "INTERNAL_ERROR", "failure_stage": phase},
        )
        for phase in get_args(JobPhase)
    )
    valid_events.extend(
        (
            "job.failed",
            {"state": "failed", "error_code": "INTERNAL_ERROR", "error_category": category},
        )
        for category in get_args(JobErrorCategory)
    )

    with app.state.database.unit_of_work() as connection:
        for event_type, payload in valid_events:
            repository.append_event(
                connection,
                job_id=job["id"],
                event_type=event_type,
                payload=payload,
                created_at=now,
            )

    with app.state.database.unit_of_work(write=False) as connection:
        events = repository.events_after(connection, job_id=job["id"], after_event_id=0)

    assert [(event.event_type, event.payload) for event in events] == [
        ("job.queued", {"state": "queued", "stage": "queued"}),
        *valid_events,
    ]


@pytest.mark.parametrize(
    ("event_type", "payload"),
    [
        ("job.queued", {"state": "queued", "stage": "queued", "unexpected": "marker"}),
        ("job.unknown", {"state": "queued", "stage": "queued"}),
        ("job.queued", {"state": "running", "stage": "queued"}),
        ("job.cancelled", {"state": None}),
        ("job.progress", {"state": "running", "stage": "new-stage", "phase": "csv_sniffing"}),
        ("job.progress", {"state": "running", "stage": "validating", "phase": "unknown-phase"}),
        ("job.progress", {"state": "running", "stage": "validating", "phase": 42}),
        (
            "job.failed",
            {"state": "failed", "error_code": "INTERNAL_ERROR", "failure_stage": "new-phase"},
        ),
        ("job.failed", {"state": "failed", "error_code": "INTERNAL_ERROR", "failure_stage": 42}),
        (
            "job.failed",
            {
                "state": "failed",
                "error_code": "INTERNAL_ERROR",
                "error_category": "private category",
            },
        ),
        ("job.failed", {"state": "failed", "error_code": "internal_error"}),
        ("job.failed", {"state": "failed", "error_code": "INVALID CODE"}),
        ("job.failed", {"state": "failed", "error_code": "A" * 65}),
        (
            "job.progress",
            {
                "state": "running",
                "stage": "free-form-stage",
                "completed": 0,
                "total": 1,
                "unit": "rows",
            },
        ),
        (
            "job.progress",
            {
                "state": "running",
                "stage": "validating",
                "completed": 0,
                "total": 1,
                "unit": "free-form-unit",
            },
        ),
        (
            "job.progress",
            {
                "state": "running",
                "stage": "validating",
                "completed": True,
                "total": 1,
                "unit": "rows",
            },
        ),
        (
            "job.progress",
            {
                "state": "running",
                "stage": "validating",
                "completed": 0,
                "total": False,
                "unit": "rows",
            },
        ),
        (
            "job.progress",
            {
                "state": "running",
                "stage": "validating",
                "completed": -1,
                "total": 1,
                "unit": "rows",
            },
        ),
        (
            "job.progress",
            {
                "state": "running",
                "stage": "validating",
                "completed": 0,
                "total": -1,
                "unit": "rows",
            },
        ),
        ("job.started", {"state": "running", "attempt": True}),
        ("job.started", {"state": "running", "attempt": 0}),
        ("job.failed", {"state": "failed", "error_code": "INTERNAL_ERROR", "error_category": None}),
        ("job.failed", {"state": "failed", "error_code": "INTERNAL_ERROR", "failure_stage": None}),
        ("job.progress", [{"state": "running", "stage": "validating"}]),
        (
            "job.progress",
            {"state": "running", "stage": "validating", "phase": "csv_sniffing", "extra": []},
        ),
        ("job.progress", {"state": "running", "stage": "validating", "phase": None}),
        (
            "job.progress",
            {"state": "running", "stage": "validating", "completed": 0, "unit": "rows"},
        ),
        ("job.failed", {"state": "failed"}),
        (
            "job.progress",
            {
                "state": "running",
                "stage": "validating",
                "completed": 0,
                "total": 1,
                "unit": "rows",
                "phase": "csv_sniffing",
            },
        ),
    ],
)
def test_repository_rejects_invalid_event_without_persisting_or_streaming(
    job_context: Any, event_type: Any, payload: Any
) -> None:
    app, client, project_id, source_id = job_context
    job = _create_job(client, project_id, source_id).json()
    repository = JobRepository()

    with pytest.raises(ValueError, match=r"^Job event payload is invalid\.$"):
        with app.state.database.unit_of_work() as connection:
            repository.append_event(
                connection,
                job_id=job["id"],
                event_type=event_type,
                payload=payload,
                created_at=job["created_at"],
            )

    with app.state.database.unit_of_work(write=False) as connection:
        rows = connection.execute(
            "SELECT event_no FROM job_events WHERE job_id = ? ORDER BY event_no",
            (job["id"],),
        ).fetchall()
        events = repository.events_after(connection, job_id=job["id"], after_event_id=0)
    assert [int(row["event_no"]) for row in rows] == [1]
    assert [(event.event_type, event.payload) for event in events] == [
        ("job.queued", {"state": "queued", "stage": "queued"})
    ]

    app.state.job_service.cancel(project_id, job["id"])
    streamed = client.get(
        f"/api/v1/projects/{project_id}/jobs/{job['id']}/events",
        headers={"Last-Event-ID": "0"},
    )
    assert streamed.status_code == 200
    assert "id: 1\nevent: job.queued" in streamed.text
    assert "id: 2\nevent: job.cancelled" in streamed.text
    assert "id: 3\n" not in streamed.text
    assert "marker" not in streamed.text


def test_event_read_path_rejects_malformed_persisted_payload(job_context: Any) -> None:
    app, client, project_id, source_id = job_context
    job = _create_job(client, project_id, source_id).json()
    with app.state.database.unit_of_work() as connection:
        connection.execute(
            """INSERT INTO job_events(job_id, event_no, event_type, payload_json, created_at)
               VALUES (?, 2, 'job.progress', ?, ?)""",
            (
                job["id"],
                '{"state":"running","stage":"validating","unknown":"marker"}',
                job["created_at"],
            ),
        )

    repository = JobRepository()
    with pytest.raises(ValueError, match=r"^Job event payload is invalid\.$"):
        with app.state.database.unit_of_work(write=False) as connection:
            repository.events_after(connection, job_id=job["id"], after_event_id=0)

    app.state.job_service.cancel(project_id, job["id"])
    streamed = client.get(
        f"/api/v1/projects/{project_id}/jobs/{job['id']}/events",
        headers={"Last-Event-ID": "0"},
    )
    assert streamed.status_code == 200
    assert "event: job.progress" not in streamed.text
    assert "marker" not in streamed.text
