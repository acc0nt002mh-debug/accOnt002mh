from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.jobs.worker import JobWorker
from app.main import create_app

WRITE_HEADERS = {"Origin": "http://127.0.0.1:5173", "X-XADB-Client": "web"}


def _create_project(client: TestClient, name: str) -> str:
    response = client.post(
        "/api/v1/projects",
        headers={**WRITE_HEADERS, "Idempotency-Key": f"project-{name}"},
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_dataset(client: TestClient, project_id: str, name: str) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=WRITE_HEADERS,
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload(client: TestClient, project_id: str, filename: str, data: bytes) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=WRITE_HEADERS,
        files={"file": (filename, data, "text/csv")},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _run_conversion(
    client: TestClient,
    app: Any,
    *,
    project_id: str,
    dataset_id: str,
    source_id: str,
    idempotency_key: str,
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
        headers={**WRITE_HEADERS, "Idempotency-Key": idempotency_key},
        json={},
    )
    assert response.status_code == 202, response.text
    assert response.json()["dataset_id"] == dataset_id
    worker = JobWorker(
        app.state.job_service,
        {"source_conversion": app.state.dataset_service.handle_conversion},
        worker_id=f"dataset-identity-worker-{idempotency_key}",
        lease_seconds=5,
    )
    assert worker.run_once()
    job = client.get(f"/api/v1/projects/{project_id}/jobs/{response.json()['id']}")
    assert job.status_code == 200
    assert job.json()["state"] == "succeeded", job.text
    return job.json()


def test_explicit_datasets_preserve_identity_provenance_versions_and_replay(
    tmp_path: Any, settings_factory: Any
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    content = b"id,value\n0001,one\n0002,two\n"
    revised = b"id,value\n0003,three\n"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Dataset identity")
        dataset_alpha = _create_dataset(client, project_id, "Customers")
        dataset_beta = _create_dataset(client, project_id, "Customers Archive")
        assert dataset_alpha["id"] != dataset_beta["id"]

        duplicate_name = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=WRITE_HEADERS,
            json={"name": " customers "},
        )
        assert duplicate_name.status_code == 409
        assert duplicate_name.json()["code"] == "DATASET_NAME_EXISTS"
        expanded_casefold = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=WRITE_HEADERS,
            json={"name": "\ufb03" * 120},
        )
        assert expanded_casefold.status_code == 201, expanded_casefold.text
        casefold_duplicate = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            headers=WRITE_HEADERS,
            json={"name": "\ufb03" * 120},
        )
        assert casefold_duplicate.status_code == 409
        assert casefold_duplicate.json()["code"] == "DATASET_NAME_EXISTS"

        source_one = _upload(client, project_id, "same.csv", content)
        source_two = _upload(client, project_id, "same.csv", content)
        assert source_one["id"] != source_two["id"]
        assert source_one["sha256"] == source_two["sha256"]
        assert source_two["duplicate_of"] == source_one["id"]

        job_alpha_v1 = _run_conversion(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_alpha["id"],
            source_id=source_one["id"],
            idempotency_key="alpha-v1",
        )
        job_beta_v1 = _run_conversion(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_beta["id"],
            source_id=source_two["id"],
            idempotency_key="beta-v1",
        )
        assert job_alpha_v1["result"]["dataset_id"] == dataset_alpha["id"]
        assert job_beta_v1["result"]["dataset_id"] == dataset_beta["id"]

        replay = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_alpha['id']}/sources/"
            f"{source_one['id']}/conversions",
            headers={**WRITE_HEADERS, "Idempotency-Key": "alpha-v1"},
            json={},
        )
        assert replay.status_code == 202
        assert replay.headers.get("idempotent-replay") == "true"
        assert replay.json()["id"] == job_alpha_v1["id"]
        assert (
            len(
                client.get(
                    f"/api/v1/projects/{project_id}/datasets/{dataset_alpha['id']}/versions"
                ).json()
            )
            == 1
        )

        source_three = _upload(client, project_id, "same.csv", revised)
        job_alpha_v2 = _run_conversion(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_alpha["id"],
            source_id=source_three["id"],
            idempotency_key="alpha-v2-new-source",
        )
        job_alpha_v3 = _run_conversion(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_alpha["id"],
            source_id=source_one["id"],
            idempotency_key="alpha-v3-reprocess",
        )

        alpha_history = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset_alpha['id']}/versions"
        )
        beta_history = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset_beta['id']}/versions"
        )
        assert alpha_history.status_code == beta_history.status_code == 200
        assert [item["version_number"] for item in alpha_history.json()] == [3, 2, 1]
        assert [item["version_number"] for item in beta_history.json()] == [1]
        assert [item["source_id"] for item in alpha_history.json()] == [
            source_one["id"],
            source_three["id"],
            source_one["id"],
        ]
        assert job_alpha_v2["result"]["dataset_version_id"] == alpha_history.json()[1]["id"]
        assert job_alpha_v3["result"]["dataset_version_id"] == alpha_history.json()[0]["id"]

        detail = client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_alpha['id']}")
        assert detail.status_code == 200
        assert detail.json()["name"] == "Customers"
        assert detail.json()["version_count"] == 3
        alpha_version = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset_alpha['id']}/versions/"
            f"{alpha_history.json()[0]['id']}"
        )
        assert alpha_version.status_code == 200
        assert alpha_version.json()["version"]["source_id"] == source_one["id"]
        assert isinstance(alpha_version.json()["profile"], dict)

        other_project = _create_project(client, "Dataset isolation")
        for path in (
            f"/api/v1/projects/{other_project}/datasets/{dataset_alpha['id']}",
            f"/api/v1/projects/{other_project}/datasets/{dataset_alpha['id']}/versions",
            f"/api/v1/projects/{other_project}/datasets/{dataset_alpha['id']}/versions/"
            f"{alpha_history.json()[0]['id']}",
        ):
            hidden = client.get(path)
            assert hidden.status_code == 404
        hidden_conversion = client.post(
            f"/api/v1/projects/{other_project}/datasets/{dataset_alpha['id']}/sources/"
            f"{source_one['id']}/conversions",
            headers={**WRITE_HEADERS, "Idempotency-Key": "cross-project-convert"},
            json={},
        )
        assert hidden_conversion.status_code == 404

        wrong_dataset_version = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset_beta['id']}/versions/"
            f"{alpha_history.json()[0]['id']}"
        )
        assert wrong_dataset_version.status_code == 404

        jobs = client.get(f"/api/v1/projects/{project_id}/jobs").json()["items"]
        conversion_jobs = [job for job in jobs if job["kind"] == "source_conversion"]
        assert {job["dataset_id"] for job in conversion_jobs} == {
            dataset_alpha["id"],
            dataset_beta["id"],
        }


def test_source_only_legacy_conversion_requires_explicit_dataset(
    tmp_path: Any, settings_factory: Any
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "legacy-workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Legacy route")
        source = _upload(client, project_id, "legacy.csv", b"id\n1\n")
        response = client.post(
            f"/api/v1/projects/{project_id}/sources/{source['id']}/conversions",
            headers={**WRITE_HEADERS, "Idempotency-Key": "missing-dataset"},
            json={},
        )
        assert response.status_code == 422
        assert response.json()["code"] == "DATASET_REQUIRED"
        jobs = client.get(f"/api/v1/projects/{project_id}/jobs").json()["items"]
        assert jobs == []


def test_failed_conversion_does_not_change_sibling_dataset_state(
    tmp_path: Any, settings_factory: Any
) -> None:
    from app.core.hashing import sha256_stream

    app = create_app(settings_factory(workspace_dir=tmp_path / "sibling-isolation-workspace"))
    valid_csv = b"id,value\n000101,alpha\n000102,beta\n"
    malformed_csv = b"id,value\n1,valid\n2,too,many\n"

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id = _create_project(client, "Sibling Dataset failure isolation")
        dataset_a = _create_dataset(client, project_id, "Failure candidate")
        dataset_b = _create_dataset(client, project_id, "Unaffected sibling")

        source_a_v1 = _upload(client, project_id, "a-v1.csv", valid_csv)
        source_b_v1 = _upload(client, project_id, "b-v1.csv", valid_csv)
        job_a_v1 = _run_conversion(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_a["id"],
            source_id=source_a_v1["id"],
            idempotency_key="sibling-isolation-a-v1",
        )
        job_b_v1 = _run_conversion(
            client,
            app,
            project_id=project_id,
            dataset_id=dataset_b["id"],
            source_id=source_b_v1["id"],
            idempotency_key="sibling-isolation-b-v1",
        )

        dataset_route = f"/api/v1/projects/{project_id}/datasets"
        versions_b_route = f"/api/v1/projects/{project_id}/datasets/{dataset_b['id']}/versions"
        version_b_id = job_b_v1["result"]["dataset_version_id"]
        version_b_route = (
            f"/api/v1/projects/{project_id}/datasets/{dataset_b['id']}/versions/{version_b_id}"
        )

        datasets_before = client.get(dataset_route)
        versions_a_before = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset_a['id']}/versions"
        )
        versions_b_before = client.get(versions_b_route)
        detail_b_before = client.get(version_b_route)
        assert datasets_before.status_code == 200
        assert versions_a_before.status_code == 200
        assert versions_b_before.status_code == detail_b_before.status_code == 200
        assert len(versions_a_before.json()) == len(versions_b_before.json()) == 1
        assert versions_b_before.json()[0]["version_number"] == 1
        assert detail_b_before.json()["version"]["id"] == version_b_id

        artifact_ids = (
            detail_b_before.json()["version"]["raw_text_artifact_id"],
            detail_b_before.json()["version"]["parquet_artifact_id"],
        )
        with app.state.database.connection() as connection:
            artifacts_before = tuple(
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT id, stored_rel_path, size_bytes, sha256, state, owns_file
                    FROM artifacts
                    WHERE project_id = ? AND id IN (?, ?)
                    ORDER BY id
                    """,
                    (project_id, *artifact_ids),
                ).fetchall()
            )
            profile_before = tuple(
                connection.execute(
                    """
                    SELECT id, project_id, dataset_version_id, schema_version,
                           profile_json, created_at
                    FROM dataset_profiles WHERE project_id = ? AND dataset_version_id = ?
                    """,
                    (project_id, version_b_id),
                ).fetchone()
            )
            context_before = tuple(
                connection.execute(
                    """
                    SELECT id, project_id, dataset_version_id, schema_version,
                           policy_version, context_json, created_at
                    FROM dataset_intelligence_contexts
                    WHERE project_id = ? AND dataset_version_id = ?
                    """,
                    (project_id, version_b_id),
                ).fetchone()
            )
            job_b_before = tuple(
                connection.execute(
                    """
                    SELECT id, project_id, source_id, kind, state, payload_json,
                           result_json, attempt, fencing_token
                    FROM jobs WHERE id = ?
                    """,
                    (job_b_v1["id"],),
                ).fetchone()
            )
            events_b_before = tuple(
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT event_no, event_type, payload_json, created_at
                    FROM job_events WHERE job_id = ? ORDER BY event_no
                    """,
                    (job_b_v1["id"],),
                ).fetchall()
            )

        assert len(artifacts_before) == 2
        assert all(row[4] == "published" and row[5] == 1 for row in artifacts_before)
        for (
            _artifact_id,
            relative_path,
            expected_size,
            expected_sha256,
            _state,
            _owns_file,
        ) in artifacts_before:
            artifact_path = app.state.workspace.resolve_relative(relative_path)
            assert artifact_path.is_file()
            with artifact_path.open("rb") as artifact_file:
                actual = sha256_stream(artifact_file)
            assert actual.size_bytes == expected_size
            assert actual.sha256 == expected_sha256
        assert profile_before[2] == version_b_id
        assert context_before[2] == version_b_id
        assert job_b_before[4] == "succeeded"
        assert events_b_before

        source_a_bad = _upload(client, project_id, "a-malformed.csv", malformed_csv)
        accepted = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_a['id']}/sources/"
            f"{source_a_bad['id']}/conversions",
            headers={
                **WRITE_HEADERS,
                "Idempotency-Key": "sibling-isolation-a-failing-conversion",
            },
            json={},
        )
        assert accepted.status_code == 202, accepted.text
        failed_job_id = accepted.json()["id"]
        worker = JobWorker(
            app.state.job_service,
            {"source_conversion": app.state.dataset_service.handle_conversion},
            worker_id="sibling-isolation-failure-worker",
            lease_seconds=5,
        )
        assert worker.run_once()
        failed_job_response = client.get(f"/api/v1/projects/{project_id}/jobs/{failed_job_id}")
        assert failed_job_response.status_code == 200
        failed_job = failed_job_response.json()
        assert failed_job["state"] == "failed"
        assert failed_job["error_code"] == "CONVERSION_FAILED"
        assert failed_job["failure_stage"] == "raw_text_writing"
        assert failed_job["error_category"] == "conversion"
        assert failed_job["dataset_id"] == dataset_a["id"]

        assert (
            client.get(f"/api/v1/projects/{project_id}/sources/{source_a_bad['id']}").json()[
                "status"
            ]
            == "stored"
        )
        assert (
            client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_a['id']}/versions").json()
            == versions_a_before.json()
        )

        datasets_after = client.get(dataset_route)
        versions_b_after = client.get(versions_b_route)
        detail_b_after = client.get(version_b_route)
        assert datasets_after.status_code == 200
        assert versions_b_after.status_code == detail_b_after.status_code == 200
        assert (
            {item["id"]: item["version_count"] for item in datasets_after.json()}
            == {item["id"]: item["version_count"] for item in datasets_before.json()}
            == {dataset_a["id"]: 1, dataset_b["id"]: 1}
        )
        assert versions_b_after.json() == versions_b_before.json()
        assert detail_b_after.json() == detail_b_before.json()

        with app.state.database.connection() as connection:
            artifacts_after = tuple(
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT id, stored_rel_path, size_bytes, sha256, state, owns_file
                    FROM artifacts
                    WHERE project_id = ? AND id IN (?, ?)
                    ORDER BY id
                    """,
                    (project_id, *artifact_ids),
                ).fetchall()
            )
            profile_after = tuple(
                connection.execute(
                    """
                    SELECT id, project_id, dataset_version_id, schema_version,
                           profile_json, created_at
                    FROM dataset_profiles WHERE project_id = ? AND dataset_version_id = ?
                    """,
                    (project_id, version_b_id),
                ).fetchone()
            )
            context_after = tuple(
                connection.execute(
                    """
                    SELECT id, project_id, dataset_version_id, schema_version,
                           policy_version, context_json, created_at
                    FROM dataset_intelligence_contexts
                    WHERE project_id = ? AND dataset_version_id = ?
                    """,
                    (project_id, version_b_id),
                ).fetchone()
            )
            job_b_after = tuple(
                connection.execute(
                    """
                    SELECT id, project_id, source_id, kind, state, payload_json,
                           result_json, attempt, fencing_token
                    FROM jobs WHERE id = ?
                    """,
                    (job_b_v1["id"],),
                ).fetchone()
            )
            events_b_after = tuple(
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT event_no, event_type, payload_json, created_at
                    FROM job_events WHERE job_id = ? ORDER BY event_no
                    """,
                    (job_b_v1["id"],),
                ).fetchall()
            )

        assert artifacts_after == artifacts_before
        assert profile_after == profile_before
        assert context_after == context_before
        assert job_b_after == job_b_before
        assert events_b_after == events_b_before
        project_jobs = client.get(f"/api/v1/projects/{project_id}/jobs")
        assert project_jobs.status_code == 200
        jobs_by_id = {item["id"]: item for item in project_jobs.json()["items"]}
        assert jobs_by_id[job_a_v1["id"]]["dataset_id"] == dataset_a["id"]
        assert jobs_by_id[job_b_v1["id"]]["dataset_id"] == dataset_b["id"]
        assert jobs_by_id[failed_job_id]["dataset_id"] == dataset_a["id"]
