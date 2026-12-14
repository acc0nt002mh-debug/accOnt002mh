from __future__ import annotations

import json
import sqlite3
from io import BytesIO
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from app.datasets.conversion import DuckDBConversionEngine, EmptyDatasetOutputError
from app.datasets.service import DatasetService
from app.jobs.worker import JobWorker
from app.main import create_app

WRITE_HEADERS = {"Origin": "http://127.0.0.1:5173", "X-XADB-Client": "web"}


def _project_and_source(
    client: TestClient,
    csv_bytes: bytes,
    *,
    filename: str = "synthetic.csv",
    media_type: str = "text/csv",
) -> tuple[str, str]:
    project = client.post(
        "/api/v1/projects",
        headers={**WRITE_HEADERS, "Idempotency-Key": "dataset-project"},
        json={"name": "Dataset Conversion Project"},
    )
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]
    upload = client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=WRITE_HEADERS,
        files={"file": (filename, csv_bytes, media_type)},
    )
    assert upload.status_code == 201, upload.text
    dataset = client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=WRITE_HEADERS,
        json={"name": "Synthetic Dataset"},
    )
    assert dataset.status_code == 201, dataset.text
    return project_id, upload.json()["id"], dataset.json()["id"]


def _run_conversion(
    client: TestClient, app: Any, project_id: str, dataset_id: str, source_id: str, key: str
) -> Any:
    accepted = client.post(
        f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
        headers={**WRITE_HEADERS, "Idempotency-Key": key},
        json={},
    )
    assert accepted.status_code == 202, accepted.text
    worker = JobWorker(
        app.state.job_service,
        {"source_conversion": app.state.dataset_service.handle_conversion},
        worker_id="format-conversion-test-worker",
        lease_seconds=5,
    )
    assert worker.run_once()
    return client.get(f"/api/v1/projects/{project_id}/jobs/{accepted.json()['id']}")


def test_csv_job_publishes_verified_immutable_version_and_privacy_context(
    tmp_path: Path, settings_factory: Any
) -> None:
    workspace = tmp_path / "workspace"
    app = create_app(settings_factory(workspace_dir=workspace))
    content = (
        b"identifier,quantity,nullable,conflicted\n"
        b"000123,12,,1\n"
        b"000124,13,\\N,2\n"
        b"000125,14,,late-text\n"
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(client, content)
        accepted = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
            headers={**WRITE_HEADERS, "Idempotency-Key": "convert-synthetic"},
            json={},
        )
        assert accepted.status_code == 202, accepted.text
        job_id = accepted.json()["id"]
        datasets: DatasetService = app.state.dataset_service
        worker = JobWorker(
            app.state.job_service,
            {"source_conversion": datasets.handle_conversion},
            worker_id="conversion-test-worker",
            lease_seconds=5,
        )
        assert worker.run_once()

        job = client.get(f"/api/v1/projects/{project_id}/jobs/{job_id}")
        assert job.status_code == 200
        assert job.json()["state"] == "succeeded"
        result = job.json()["result"]
        datasets_out = client.get(f"/api/v1/projects/{project_id}/datasets")
        assert datasets_out.status_code == 200
        assert len(datasets_out.json()) == 1
        dataset_id = datasets_out.json()[0]["id"]
        version_response = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/"
            f"{result['dataset_version_id']}"
        )
        assert version_response.status_code == 200, version_response.text
        detail = version_response.json()
        version = detail["version"]
        plan_response = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/{version['id']}/plans",
            headers=WRITE_HEADERS,
            json={"user_intent": "Summarize numeric measurements"},
        )
        assert plan_response.status_code == 200, plan_response.text
        plan = plan_response.json()
        assert plan["execution_status"] == "not_executed"
        assert plan["user_approval_required"] is True
        assert plan["privacy"] == {
            "provider": "deterministic_local",
            "raw_rows_included": False,
            "raw_values_included": False,
            "filesystem_paths_included": False,
            "remote_provider_used": False,
            "remote_consent_required_before_any_remote_use": True,
        }
        plan_text = json.dumps(plan)
        for private_marker in (
            "000123",
            "late-text",
            "synthetic.csv",
            "identifier",
            "quantity",
            "nullable",
            "conflicted",
            str(workspace),
        ):
            assert private_marker not in plan_text
        assert all(
            reference.startswith("column_")
            for task in plan["tasks"]
            for reference in task["required_columns"]
        )
        assert version["row_count"] == 3
        assert version["column_count"] == 4
        columns = {column["name"]: column for column in version["schema"]}
        assert columns["identifier"]["logical_type"] == "VARCHAR"
        assert columns["identifier"]["inference"] == "identifier_preserved"
        assert columns["quantity"]["logical_type"] == "BIGINT"
        assert columns["nullable"]["logical_type"] == "VARCHAR"
        assert columns["nullable"]["null_count"] == 1
        assert columns["nullable"]["empty_string_count"] == 2
        assert columns["conflicted"]["logical_type"] == "VARCHAR"
        assert columns["conflicted"]["type_conflict_count"] == 1

        other_project = client.post(
            "/api/v1/projects",
            headers={**WRITE_HEADERS, "Idempotency-Key": "other-dataset-project"},
            json={"name": "Other Dataset Project"},
        ).json()["id"]
        cross_project = client.get(
            f"/api/v1/projects/{other_project}/datasets/{dataset_id}/versions/{version['id']}"
        )
        assert cross_project.status_code == 404
        assert "source_id" not in cross_project.json()
        hidden_plan = client.post(
            f"/api/v1/projects/{other_project}/datasets/{dataset_id}/versions/{version['id']}/plans",
            headers=WRITE_HEADERS,
            json={"user_intent": "Summarize numeric measurements"},
        )
        assert hidden_plan.status_code == 404
        assert "dataset_id" not in hidden_plan.json()

        parquet_path = app.state.workspace.resolve_relative(
            version["conversion_manifest"]["typed_artifact"]["relative_path"]
        )
        table = pq.read_table(parquet_path)
        assert table.column("column_000001").to_pylist() == ["000123", "000124", "000125"]
        assert table.column("column_000003").to_pylist() == ["", None, ""]
        assert table.column("column_000004").to_pylist() == ["1", "2", "late-text"]
        assert result["row_count"] == 3
        assert result["artifact_id"] == version["parquet_artifact_id"]
        assert len(result["schema_fingerprint"]) == 64

        with app.state.database.connection() as connection:
            source_row = connection.execute(
                "SELECT stored_rel_path, sha256, size_bytes FROM source_files WHERE id = ?",
                (source_id,),
            ).fetchone()
            context_row = connection.execute(
                "SELECT context_json FROM dataset_intelligence_contexts "
                "WHERE dataset_version_id = ?",
                (version["id"],),
            ).fetchone()
            immutable = connection.execute(
                "SELECT COUNT(*) AS count FROM dataset_versions WHERE job_id = ?", (job_id,)
            ).fetchone()
        original_path = app.state.workspace.resolve_relative(source_row["stored_rel_path"])
        assert original_path.read_bytes() == content
        assert source_row["size_bytes"] == len(content)
        assert source_row["sha256"] == version["source_sha256"]
        context_text = str(context_row["context_json"])
        assert immutable["count"] == 1
        for raw_value in ("000123", "late-text", "synthetic.csv"):
            assert raw_value not in context_text
        intelligence_context = json.loads(context_text)
        assert intelligence_context["privacy"]["raw_values_included"] is False
        assert intelligence_context["privacy"]["filesystem_paths_included"] is False
        assert intelligence_context["dataset_id"] == dataset_id

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            with app.state.database.unit_of_work() as connection:
                connection.execute(
                    "UPDATE dataset_versions SET row_count = row_count + 1 WHERE id = ?",
                    (version["id"],),
                )
        with pytest.raises(
            sqlite3.IntegrityError,
            match="Dataset Version deletion requires scoped authorization",
        ):
            with app.state.database.unit_of_work() as connection:
                connection.execute("DELETE FROM dataset_versions WHERE id = ?", (version["id"],))


def test_malformed_csv_fails_without_publishing_dataset(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "malformed-workspace"))
    malformed = b"a,b\n1,2\n3,4,unexpected\n"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(client, malformed)
        accepted = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
            headers={**WRITE_HEADERS, "Idempotency-Key": "convert-malformed"},
            json={},
        )
        datasets: DatasetService = app.state.dataset_service
        worker = JobWorker(
            app.state.job_service,
            {"source_conversion": datasets.handle_conversion},
            worker_id="malformed-test-worker",
            lease_seconds=5,
        )
        assert worker.run_once()
        result = client.get(f"/api/v1/projects/{project_id}/jobs/{accepted.json()['id']}").json()
        assert result["state"] == "failed"
        assert result["error_code"] == "CONVERSION_FAILED"
        assert result["failure_stage"] == "raw_text_writing"
        assert result["error_category"] == "conversion"
        assert client.get(f"/api/v1/projects/{project_id}/datasets").json()[0]["version_count"] == 0
        assert (
            client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions").json() == []
        )
        staging = app.state.workspace.staging_dir(project_id, accepted.json()["id"])
        assert not staging.exists()


@pytest.mark.parametrize(
    "content",
    [b"", b"first,second\n"],
    ids=["truly-empty-csv", "header-only-csv"],
)
def test_empty_csv_fails_closed_preserves_source_and_cleans_attempt(
    tmp_path: Path, settings_factory: Any, content: bytes
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "empty-csv-workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(client, content)
        job = _run_conversion(client, app, project_id, dataset_id, source_id, "empty-csv-convert")

        assert job.status_code == 200
        assert job.json()["state"] == "failed"
        assert job.json()["error_code"] == "EMPTY_DATASET_OUTPUT"
        assert job.json()["error_category"] == "conversion"
        assert job.json()["failure_stage"] == "raw_text_writing"
        assert (
            client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions").json() == []
        )

        source = client.get(f"/api/v1/projects/{project_id}/sources/{source_id}")
        assert source.status_code == 200
        assert source.json()["status"] == "stored"
        with app.state.database.connection() as connection:
            source_row = connection.execute(
                "SELECT stored_rel_path FROM source_files WHERE id = ?", (source_id,)
            ).fetchone()
        original_path = app.state.workspace.resolve_relative(source_row["stored_rel_path"])
        assert original_path.read_bytes() == content

        with app.state.database.connection() as connection:
            assert connection.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0] == 0
            assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
        assert not app.state.workspace.staging_dir(project_id, job.json()["id"]).exists()


def test_csv_completeness_mismatch_fails_without_publishing_and_preserves_source(
    tmp_path: Path,
    settings_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = b"id,value\n1,one\n2,two\n3,three\n"
    app = create_app(settings_factory(workspace_dir=tmp_path / "csv-census-mismatch"))
    original_counter = DuckDBConversionEngine._count_csv_data_records

    def mismatched_counter(
        source_path: Path,
        dialect: dict[str, Any],
        expected_columns: int,
        context: Any,
    ) -> int:
        return original_counter(source_path, dialect, expected_columns, context) + 1

    monkeypatch.setattr(
        DuckDBConversionEngine,
        "_count_csv_data_records",
        staticmethod(mismatched_counter),
    )

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(client, content)
        job = _run_conversion(client, app, project_id, dataset_id, source_id, "csv-census-mismatch")

        assert job.status_code == 200
        assert job.json()["state"] == "failed"
        assert job.json()["failure_stage"] == "raw_identity_verification"
        assert (
            client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions").json() == []
        )

        source = client.get(f"/api/v1/projects/{project_id}/sources/{source_id}")
        assert source.status_code == 200
        assert source.json()["status"] == "stored"
        with app.state.database.connection() as connection:
            source_row = connection.execute(
                "SELECT stored_rel_path FROM source_files WHERE id = ?", (source_id,)
            ).fetchone()
            assert connection.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0] == 0
            assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
        original_path = app.state.workspace.resolve_relative(source_row["stored_rel_path"])
        assert original_path.read_bytes() == content
        assert not app.state.workspace.staging_dir(project_id, job.json()["id"]).exists()


def test_zero_row_raw_parquet_is_rejected_by_default_policy(tmp_path: Path) -> None:
    raw_parquet = tmp_path / "zero-row-raw.parquet"
    pq.write_table(pa.table({"column_000001": pa.array([], type=pa.string())}), raw_parquet)
    assert pq.ParquetFile(raw_parquet).metadata.num_rows == 0

    with pytest.raises(EmptyDatasetOutputError, match="no data rows"):
        DuckDBConversionEngine._require_nonempty_parquet(raw_parquet)


def test_nonempty_loan_data_sized_csv_still_publishes_version(
    tmp_path: Path, settings_factory: Any
) -> None:
    headers = (
        "person_age,person_gender,person_education,person_income,person_emp_exp,"
        "person_home_ownership,loan_amnt,loan_intent,loan_int_rate,loan_percent_income,"
        "cb_person_cred_hist_length,credit_score,previous_loan_defaults_on_file,loan_status\n"
    )
    rows = "".join(
        f"{20 + index % 60},category,synthetic,{30000 + index % 50000},{index % 40},"
        f"owner,{1000 + index % 20000},synthetic,{1 + index % 20},0.2,"
        f"{index % 30},{500 + index % 350},false,{index % 2}\n"
        for index in range(45_000)
    )
    app = create_app(settings_factory(workspace_dir=tmp_path / "loan-data-workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(
            client, (headers + rows).encode("utf-8"), filename="loan_data.csv"
        )
        job = _run_conversion(
            client, app, project_id, dataset_id, source_id, "loan-data-sized-convert"
        )

        assert job.status_code == 200
        assert job.json()["state"] == "succeeded"
        assert job.json()["result"]["row_count"] == 45_000
        datasets = client.get(f"/api/v1/projects/{project_id}/datasets")
        assert datasets.status_code == 200
        assert len(datasets.json()) == 1
        version = client.get(
            f"/api/v1/projects/{project_id}/datasets/{datasets.json()[0]['id']}/versions/"
            f"{job.json()['result']['dataset_version_id']}"
        ).json()["version"]
        assert version["row_count"] == 45_000
        assert version["column_count"] == 14


@pytest.mark.parametrize("line_ending", [b"\n", b"\r\n"], ids=["lf", "crlf"])
def test_95_column_csv_preserves_all_rows_for_lf_and_crlf(
    tmp_path: Path, settings_factory: Any, line_ending: bytes
) -> None:
    headers = ",".join(f"field_{index:03d}" for index in range(95))
    records = []
    for offset in (0, 100, 200):
        values = [str(index + offset) for index in range(95)]
        values[1] = '"quoted, field with ""escaped"" quote"'
        records.append(",".join(values))
    separator = line_ending.decode("ascii")
    content = (separator.join([headers, *records]) + separator).encode("utf-8")
    app = create_app(settings_factory(workspace_dir=tmp_path / "newline-workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(client, content)
        job = _run_conversion(client, app, project_id, dataset_id, source_id, "newline-convert")

        assert job.status_code == 200
        assert job.json()["state"] == "succeeded", job.text
        assert job.json()["result"]["row_count"] == 3
        dataset = client.get(f"/api/v1/projects/{project_id}/datasets").json()[0]
        detail = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset['id']}/versions/"
            f"{job.json()['result']['dataset_version_id']}"
        ).json()
        assert detail["version"]["row_count"] == 3
        assert detail["version"]["column_count"] == 95


def test_csv_comments_and_quoted_multiline_records_match_independent_census(
    tmp_path: Path, settings_factory: Any
) -> None:
    content = (
        b"name,value\n"
        b"# ignored comment\n"
        b'alpha,"first line\n# quoted content\nlast line"\n'
        b"# second ignored comment\n"
        b"beta,two\n"
    )
    app = create_app(settings_factory(workspace_dir=tmp_path / "csv-comments-workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(client, content)
        job = _run_conversion(
            client, app, project_id, dataset_id, source_id, "csv-comments-convert"
        )

        assert job.status_code == 200
        assert job.json()["state"] == "succeeded", job.text
        assert job.json()["result"]["row_count"] == 2


def test_database_publication_failure_cleans_unreferenced_parquet_files(
    tmp_path: Path, settings_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "publish-failure-workspace"))
    content = b"id,value\n000123,synthetic\n"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(client, content)
        accepted = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/sources/{source_id}/conversions",
            headers={**WRITE_HEADERS, "Idempotency-Key": "convert-publish-failure"},
            json={},
        )
        assert accepted.status_code == 202
        service: DatasetService = app.state.dataset_service

        def fail_publish(*_args: Any, **_kwargs: Any) -> Any:
            raise sqlite3.IntegrityError("forced database publication failure")

        monkeypatch.setattr(service.repository, "publish_version", fail_publish)
        worker = JobWorker(
            app.state.job_service,
            {"source_conversion": service.handle_conversion},
            worker_id="publication-failure-worker",
            lease_seconds=5,
        )
        assert worker.run_once()

        job = client.get(f"/api/v1/projects/{project_id}/jobs/{accepted.json()['id']}").json()
        assert job["state"] == "failed"
        assert job["error_code"] == "CONVERSION_FAILED"
        assert job["failure_stage"] == "publication"
        assert job["error_category"] == "database"
        assert (
            client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions").json() == []
        )
        with app.state.database.connection() as connection:
            assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
            assert connection.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0] == 0
        artifacts = app.state.workspace.project_dir(project_id) / "artifacts"
        assert not artifacts.exists() or not tuple(artifacts.rglob("*.parquet"))
        source = client.get(f"/api/v1/projects/{project_id}/sources/{source_id}")
        assert source.status_code == 200
        assert source.json()["status"] == "stored"


def test_ndjson_job_preserves_text_null_empty_and_late_conflict(
    tmp_path: Path, settings_factory: Any
) -> None:
    workspace = tmp_path / "ndjson-workspace"
    app = create_app(settings_factory(workspace_dir=workspace))
    content = (
        b'{"identifier":"000123","amount":1.20,"empty":"","nullable":null,'
        b'"mixed":1,"nested":{"flag":true}}\n'
        b'{"identifier":"000124","amount":2e3,"empty":"x","nullable":"",'
        b'"mixed":"late","nested":[2]}\n'
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(
            client, content, filename="telemetry.ndjson", media_type="application/x-ndjson"
        )
        job = _run_conversion(client, app, project_id, dataset_id, source_id, "ndjson-convert")
        assert job.status_code == 200
        assert job.json()["state"] == "succeeded", job.text
        result = job.json()["result"]
        dataset = client.get(f"/api/v1/projects/{project_id}/datasets").json()[0]
        detail = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset['id']}/versions/"
            f"{result['dataset_version_id']}"
        ).json()
        version = detail["version"]
        columns = {column["name"]: column for column in version["schema"]}
        assert columns["identifier"]["logical_type"] == "VARCHAR"
        assert columns["amount"]["logical_type"] == "VARCHAR"
        assert columns["mixed"]["type_conflict_count"] == 1
        assert columns["nullable"]["null_count"] == 1
        assert columns["empty"]["empty_string_count"] == 1
        typed_path = app.state.workspace.resolve_relative(
            version["conversion_manifest"]["typed_artifact"]["relative_path"]
        )
        typed = pq.read_table(typed_path)
        assert typed.column("column_000001").to_pylist() == ["000123", "000124"]
        assert typed.column("column_000002").to_pylist() == ["1.20", "2e3"]
        assert typed.column("column_000003").to_pylist() == ["", "x"]
        assert typed.column("column_000004").to_pylist() == [None, ""]
        assert typed.column("column_000005").to_pylist() == ["1", "late"]
        assert typed.column("column_000006").to_pylist() == ['{"flag":true}', "[2]"]
        with app.state.database.connection() as connection:
            stored_path = connection.execute(
                "SELECT stored_rel_path FROM source_files WHERE id = ?", (source_id,)
            ).fetchone()["stored_rel_path"]
        original_path = app.state.workspace.resolve_relative(stored_path)
        assert original_path.read_bytes() == content
        assert version["conversion_manifest"]["dialect"]["record_policy"] == (
            "one_json_object_per_line"
        )


def test_ndjson_duplicate_keys_fail_without_dataset_publication(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "ndjson-malformed-workspace"))
    content = b'{"id":"0001","id":"0002"}\n'
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(
            client, content, filename="duplicate.ndjson", media_type="application/x-ndjson"
        )
        job = _run_conversion(client, app, project_id, dataset_id, source_id, "ndjson-duplicate")
        assert job.json()["state"] == "failed"
        assert job.json()["error_code"] == "CONVERSION_FAILED"
        assert (
            client.get(f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions").json() == []
        )


def test_tsv_job_uses_tab_delimited_raw_text_pipeline(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "tsv-workspace"))
    content = b"identifier\tcount\n000009\t2\n000010\t3\n"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(
            client, content, filename="telemetry.tsv", media_type="text/tab-separated-values"
        )
        job = _run_conversion(client, app, project_id, dataset_id, source_id, "tsv-convert")
        assert job.json()["state"] == "succeeded", job.text
        result = job.json()["result"]
        dataset = client.get(f"/api/v1/projects/{project_id}/datasets").json()[0]
        detail = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset['id']}/versions/"
            f"{result['dataset_version_id']}"
        ).json()
        version = detail["version"]
        assert version["row_count"] == 2
        assert version["conversion_manifest"]["dialect"]["delimiter"] == "\t"
        typed_path = app.state.workspace.resolve_relative(
            version["conversion_manifest"]["typed_artifact"]["relative_path"]
        )
        table = pq.read_table(typed_path)
        assert table.column("column_000001").to_pylist() == ["000009", "000010"]
        assert table.column("column_000002").to_pylist() == [2, 3]


def test_existing_parquet_is_validated_and_referenced_without_rewrite(
    tmp_path: Path, settings_factory: Any
) -> None:
    workspace = tmp_path / "parquet-workspace"
    app = create_app(settings_factory(workspace_dir=workspace))
    buffer = BytesIO()
    pq.write_table(
        pa.table({"identifier": ["000123", "000124"], "measurement": [1.5, 2.5]}), buffer
    )
    original = buffer.getvalue()
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project_id, source_id, dataset_id = _project_and_source(
            client,
            original,
            filename="already-parquet.parquet",
            media_type="application/vnd.apache.parquet",
        )
        job = _run_conversion(client, app, project_id, dataset_id, source_id, "parquet-validate")
        assert job.json()["state"] == "succeeded", job.text
        result = job.json()["result"]
        dataset = client.get(f"/api/v1/projects/{project_id}/datasets").json()[0]
        detail = client.get(
            f"/api/v1/projects/{project_id}/datasets/{dataset['id']}/versions/"
            f"{result['dataset_version_id']}"
        ).json()
        version = detail["version"]
        manifest = version["conversion_manifest"]
        assert version["row_count"] == 2
        assert version["raw_text_artifact_id"] is None
        assert manifest["conversion_engine"] == "pyarrow_validation"
        assert manifest["validation"] == "full_batch_decode"
        assert manifest["typed_artifact"]["references_original_source"] is True
        with app.state.database.connection() as connection:
            stored_path = connection.execute(
                "SELECT stored_rel_path FROM source_files WHERE id = ?", (source_id,)
            ).fetchone()["stored_rel_path"]
        assert manifest["typed_artifact"]["relative_path"] == stored_path
        source_path = app.state.workspace.resolve_relative(stored_path)
        assert source_path.read_bytes() == original
        with app.state.database.connection() as connection:
            artifact = connection.execute(
                "SELECT owns_file, stored_rel_path, state FROM artifacts WHERE id = ?",
                (version["parquet_artifact_id"],),
            ).fetchone()
            context = connection.execute(
                "SELECT context_json FROM dataset_intelligence_contexts "
                "WHERE dataset_version_id = ?",
                (version["id"],),
            ).fetchone()["context_json"]
        assert artifact["owns_file"] == 0
        assert artifact["stored_rel_path"] == stored_path
        assert artifact["state"] == "published"
        assert "identifier" not in context
        assert "measurement" not in context
        assert "000123" not in context
        assert '"cardinality_class":"unknown"' in context
        proposal = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset['id']}/versions/"
            f"{version['id']}/plans",
            headers=WRITE_HEADERS,
            json={"user_intent": "Review the measurements"},
        )
        assert proposal.status_code == 200, proposal.text
        assert proposal.json()["execution_status"] == "not_executed"
