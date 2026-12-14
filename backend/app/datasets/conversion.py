from __future__ import annotations

import codecs
import csv
import json
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

import duckdb
import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.compute as pc  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

from app.datasets.models import ColumnSchema, LogicalType
from app.jobs.models import JobProgress

_INTEGER_PATTERN = r"^(0|-?[1-9][0-9]*)$"
_DECIMAL_PATTERN = r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$"
_DATE_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
_NDJSON_MAX_RECORD_BYTES = 8 * 1024 * 1024
_NDJSON_BATCH_BYTES = 16 * 1024 * 1024


class _JsonNumber(str):
    """Keeps the source spelling of a JSON numeric token during raw-text staging."""


_IDENTIFIER_HINT = re.compile(
    r"(^id$|(^|[_\s-])id$|identifier|serial|(^|[_\s-])(zip|postal|code|key)([_\s-]|$))", re.I
)
Inference = Literal["full_data_census", "identifier_preserved", "text_fallback"]


class CheckpointContext(Protocol):
    @property
    def job(self) -> Any: ...

    @property
    def service(self) -> Any: ...

    @property
    def worker_id(self) -> str: ...

    def checkpoint(self) -> None: ...

    def report(self, progress: Any) -> None: ...

    def report_phase(self, phase: str) -> None: ...


@dataclass(frozen=True, slots=True)
class ConversionReport:
    schema: tuple[ColumnSchema, ...]
    row_count: int
    source_headers: tuple[str, ...]
    dialect: dict[str, Any]
    profile: dict[str, Any]


class EmptyDatasetOutputError(ValueError):
    """Raised when a source produces no data rows under the default policy."""


class _CsvLogicalRecordCensus:
    """Count strict CSV records without retaining field values or source rows."""

    def __init__(
        self,
        *,
        delimiter: str,
        quote: str,
        escape: str,
        comment: str,
        has_header: bool,
        expected_columns: int,
    ) -> None:
        if (
            len(delimiter) != 1
            or len(quote) > 1
            or len(escape) > 1
            or len(comment) > 1
            or expected_columns < 1
        ):
            raise ValueError("CSV dialect cannot be independently validated.")
        self.delimiter = delimiter
        self.quote = quote
        self.escape = escape
        self.comment = comment
        self.header_pending = has_header
        self.expected_columns = expected_columns
        self.state = "field_start"
        self.field_count = 1
        self.record_started = False
        self.escape_pending = False
        self.quote_pending = False
        self.comment_pending = False
        self.ignore_lf_after_cr = False
        self.data_record_count = 0

    def feed(self, text: str) -> None:
        for character in text:
            self._consume(character)

    def finish(self) -> int:
        if self.quote_pending:
            self.quote_pending = False
            self.state = "after_quote"
        if self.escape_pending or self.state == "quoted":
            raise ValueError("CSV contains an incomplete quoted or escaped record.")
        if self.record_started:
            self._finish_record()
        return self.data_record_count

    def _consume(self, character: str) -> None:
        if self.ignore_lf_after_cr:
            self.ignore_lf_after_cr = False
            if character == "\n":
                return

        if self.comment_pending:
            if character in "\r\n":
                self.comment_pending = False
                self.ignore_lf_after_cr = character == "\r"
            return

        if self.state == "quoted" and self.quote_pending:
            self.quote_pending = False
            if character == self.quote:
                # A doubled quote is one literal quote in a quoted field.
                return
            self.state = "after_quote"

        if self.escape_pending:
            self.escape_pending = False
            self.record_started = True
            return

        if self.state == "quoted":
            if self.escape and self.escape != self.quote and character == self.escape:
                self.escape_pending = True
            elif character == self.quote:
                self.quote_pending = True
            return

        if self.state == "after_quote":
            if character == self.delimiter:
                self.field_count += 1
                self.state = "field_start"
            elif character in "\r\n":
                self._finish_record()
                self.ignore_lf_after_cr = character == "\r"
            elif character in " \t":
                # DuckDB accepts horizontal whitespace after a closing quote.
                pass
            else:
                raise ValueError("CSV contains characters after a closing quote.")
            return

        if (
            self.state == "field_start"
            and not self.record_started
            and self.comment
            and character == self.comment
        ):
            self.comment_pending = True
            return

        if character in "\r\n":
            self._finish_record()
            self.ignore_lf_after_cr = character == "\r"
        elif self.state == "field_start" and character == self.quote and self.quote:
            self.state = "quoted"
            self.record_started = True
        elif character == self.delimiter:
            self.field_count += 1
            self.record_started = True
            self.state = "field_start"
        elif self.escape and self.escape != self.quote and character == self.escape:
            self.escape_pending = True
            self.record_started = True
            self.state = "unquoted"
        else:
            # Quotes inside unquoted fields are literal, matching the existing
            # Python header reader and DuckDB's strict reader for this dialect.
            self.record_started = True
            self.state = "unquoted"

    def _finish_record(self) -> None:
        if self.record_started:
            if self.field_count != self.expected_columns:
                raise ValueError("CSV logical record has an inconsistent field count.")
            if self.header_pending:
                self.header_pending = False
            else:
                self.data_record_count += 1
        self.state = "field_start"
        self.field_count = 1
        self.record_started = False
        self.escape_pending = False
        self.quote_pending = False


class DuckDBConversionEngine:
    """Bounded-memory CSV/TSV raw-text and typed Parquet converter."""

    def __init__(
        self,
        *,
        memory_limit: str = "2GB",
        temp_directory_limit_bytes: int = 10_737_418_240,
        threads: int = 2,
    ) -> None:
        if threads < 1 or threads > 4 or temp_directory_limit_bytes <= 0:
            raise ValueError("DuckDB conversion limits are invalid.")
        self.memory_limit = memory_limit
        self.temp_directory_limit_bytes = temp_directory_limit_bytes
        self.threads = threads

    def run(
        self,
        source_path: Path,
        raw_parquet_path: Path,
        typed_parquet_path: Path,
        temp_directory: Path,
        context: CheckpointContext,
    ) -> ConversionReport:
        temp_directory.mkdir(parents=True, exist_ok=True)
        raw_parquet_path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect(temp_directory)
        try:
            self._report_phase(context, "csv_sniffing")
            sniff = self._interruptibly(
                connection,
                lambda: connection.execute(
                    "SELECT * FROM sniff_csv(?, sample_size = 20480)", [str(source_path)]
                ).fetchone(),
                context,
            )
            if sniff is None:
                raise EmptyDatasetOutputError("CSV input produced no data rows.")
            dialect, headers, column_ids = self._dialect_and_header(source_path, sniff)
            column_map = {column_id: "VARCHAR" for column_id in column_ids}
            reader_sql = """SELECT * FROM read_csv(
                ?, auto_detect = false, delim = ?, quote = ?, escape = ?, skip = ?,
                comment = ?, header = ?, columns = ?, nullstr = ?,
                strict_mode = true, ignore_errors = false
            )"""
            reader_parameters = [
                str(source_path),
                dialect["delimiter"],
                dialect["quote"],
                dialect["escape"],
                dialect["skip_rows"],
                dialect["comment"],
                dialect["header"],
                column_map,
                r"\N",
            ]
            self._report_phase(context, "raw_text_writing")
            raw_query = self._interruptibly(
                connection,
                lambda: connection.execute(
                    "COPY ("
                    + reader_sql
                    + ") TO "
                    + self._sql_string(self._sql_path(raw_parquet_path))
                    + " (FORMAT PARQUET, COMPRESSION ZSTD)",
                    reader_parameters,
                ),
                context,
            )
            del raw_query
            raw_row_count = self._require_nonempty_parquet(raw_parquet_path)
            self._report_phase(context, "raw_identity_verification")
            self._verify_csv_record_count(
                source_path,
                dialect,
                len(column_ids),
                raw_row_count,
                context,
            )
            self._verify_raw_text_identity(
                connection, reader_sql, reader_parameters, raw_parquet_path, context
            )
            return self._finish_raw_pipeline(
                connection,
                raw_parquet_path,
                typed_parquet_path,
                headers,
                column_ids,
                dialect,
                context,
            )
        finally:
            connection.close()

    def run_ndjson(
        self,
        source_path: Path,
        raw_parquet_path: Path,
        typed_parquet_path: Path,
        temp_directory: Path,
        context: CheckpointContext,
    ) -> ConversionReport:
        """Convert object-per-line JSON using text fields before full-data inference."""
        temp_directory.mkdir(parents=True, exist_ok=True)
        raw_parquet_path.parent.mkdir(parents=True, exist_ok=True)
        self._report_phase(context, "ndjson_text_staging")
        headers, source_rows = self._scan_ndjson(source_path, context)
        if not headers:
            raise ValueError("NDJSON records contain no columns.")
        column_ids = tuple(f"column_{index + 1:06d}" for index in range(len(headers)))
        self._report_phase(context, "raw_text_writing")
        self._write_ndjson_raw(source_path, raw_parquet_path, headers, column_ids, context)
        self._require_nonempty_parquet(raw_parquet_path)
        self._report_phase(context, "raw_identity_verification")
        self._verify_ndjson_raw_identity(
            source_path, raw_parquet_path, headers, column_ids, source_rows, context
        )

        connection = self._connect(temp_directory)
        try:
            dialect = {
                "format": "ndjson",
                "encoding": "utf-8",
                "record_policy": "one_json_object_per_line",
                "nested_value_policy": "compact_json_text",
                "null_policy": "json_null_to_parquet_null",
                "empty_string_policy": "preserve_empty_string",
                "max_record_bytes": _NDJSON_MAX_RECORD_BYTES,
            }
            return self._finish_raw_pipeline(
                connection,
                raw_parquet_path,
                typed_parquet_path,
                headers,
                column_ids,
                dialect,
                context,
            )
        finally:
            connection.close()

    @staticmethod
    def inspect_existing_parquet(
        source_path: Path, context: CheckpointContext
    ) -> tuple[tuple[ColumnSchema, ...], int, dict[str, Any]]:
        """Fully decode an existing Parquet file and summarize it without rewriting it."""
        if pq.read_metadata(source_path).num_rows == 0:
            raise EmptyDatasetOutputError("Parquet input contains no data rows.")
        parquet = pq.ParquetFile(source_path)
        arrow_schema = parquet.schema_arrow
        names = arrow_schema.names
        if not names or any(not name for name in names) or len(names) != len(set(names)):
            raise ValueError("Parquet field names must be non-empty and unique.")

        null_counts = [0] * len(names)
        empty_counts = [0] * len(names)
        decoded_rows = 0
        for batch in parquet.iter_batches(batch_size=8192):
            decoded_rows += batch.num_rows
            for index, column in enumerate(batch.columns):
                null_counts[index] += column.null_count
                field_type = arrow_schema.field(index).type
                if pa.types.is_string(field_type) or pa.types.is_large_string(field_type):
                    empty_value = pc.sum(pc.cast(pc.equal(column, ""), pa.int64())).as_py()
                    empty_counts[index] += int(empty_value or 0)
            if decoded_rows % 65_536 < batch.num_rows:
                context.checkpoint()
                context.report(
                    JobProgress(
                        stage="verifying",
                        completed=decoded_rows,
                        total=parquet.metadata.num_rows,
                        unit="rows",
                    )
                )
        if decoded_rows != parquet.metadata.num_rows:
            raise ValueError("Full Parquet decoding returned an inconsistent row count.")

        schema: list[ColumnSchema] = []
        profile_columns: list[dict[str, Any]] = []
        row_count = decoded_rows
        for index, name in enumerate(names):
            field_type = arrow_schema.field(index).type
            logical_type = DuckDBConversionEngine._parquet_logical_type(field_type)
            column_id = f"column_{index + 1:06d}"
            null_count = null_counts[index]
            empty_count = empty_counts[index]
            schema.append(
                ColumnSchema(
                    position=index,
                    column_id=column_id,
                    name=name,
                    logical_type=logical_type,
                    null_count=null_count,
                    empty_string_count=empty_count,
                    type_conflict_count=0,
                    inference="preserved_parquet_schema",
                )
            )
            profile_columns.append(
                {
                    "column_id": column_id,
                    "name": name,
                    "position": index,
                    "logical_type": logical_type,
                    "null_count": {"value": null_count, "accuracy": "exact"},
                    "null_percentage": {
                        "value": null_count * 100.0 / row_count if row_count else 0.0,
                        "accuracy": "exact",
                    },
                    "empty_string_count": {"value": empty_count, "accuracy": "exact"},
                    "distinct_count": {"value": None, "accuracy": "not_computed"},
                    "inference": "preserved_parquet_schema",
                    "type_conflict_count": {"value": 0, "accuracy": "not_computed"},
                    "warnings": [],
                }
            )
        profile = {
            "schema_version": 1,
            "row_count": {"value": row_count, "accuracy": "exact"},
            "column_count": len(schema),
            "columns": profile_columns,
            "quality": {
                "warnings": ["DISTINCT_COUNTS_NOT_COMPUTED_FOR_EXISTING_PARQUET"],
                "duplicate_rows": {"status": "not_computed", "accuracy": "not_applicable"},
            },
        }
        return tuple(schema), row_count, profile

    @staticmethod
    def _require_nonempty_parquet(path: Path) -> int:
        """Reject empty output from its footer before downstream conversion stages."""
        row_count = pq.read_metadata(path).num_rows
        if row_count == 0:
            raise EmptyDatasetOutputError("Parsed input produced no data rows.")
        return int(row_count)

    @staticmethod
    def _verify_csv_record_count(
        source_path: Path,
        dialect: dict[str, Any],
        expected_columns: int,
        raw_row_count: int,
        context: CheckpointContext,
    ) -> None:
        """Compare an independent streaming CSV census with Raw Text Parquet."""
        source_row_count = DuckDBConversionEngine._count_csv_data_records(
            source_path, dialect, expected_columns, context
        )
        if source_row_count != raw_row_count:
            raise ValueError("Independent CSV logical-record count differs from Raw Text Parquet.")

    @staticmethod
    def _count_csv_data_records(
        source_path: Path,
        dialect: dict[str, Any],
        expected_columns: int,
        context: CheckpointContext,
    ) -> int:
        """Independently count CSV data records with a constant-memory scanner.

        This scanner uses the sniffed one-character dialect but does not use
        DuckDB or Python's value-producing CSV reader. It retains parser state
        only, so quoted multiline fields do not require buffering a whole row.
        """
        if int(dialect.get("skip_rows", 0)) != 0:
            raise ValueError("CSV preamble skipping is not enabled by this converter.")
        census = _CsvLogicalRecordCensus(
            delimiter=str(dialect["delimiter"]),
            quote=str(dialect["quote"]),
            escape=str(dialect["escape"]),
            comment=str(dialect["comment"]),
            has_header=bool(dialect["header"]),
            expected_columns=expected_columns,
        )
        decoder = codecs.getincrementaldecoder("utf-8-sig")("strict")
        source_size = source_path.stat().st_size
        bytes_scanned = 0
        next_checkpoint = 1_048_576
        context.checkpoint()
        with source_path.open("rb") as stream:
            while chunk := stream.read(65_536):
                bytes_scanned += len(chunk)
                census.feed(decoder.decode(chunk, final=False))
                while bytes_scanned >= next_checkpoint:
                    context.checkpoint()
                    context.report(
                        JobProgress(
                            stage="verifying",
                            completed=min(bytes_scanned, source_size),
                            total=source_size,
                            unit="bytes",
                        )
                    )
                    next_checkpoint += 1_048_576
            census.feed(decoder.decode(b"", final=True))
        context.checkpoint()
        return census.finish()

    @staticmethod
    def _parquet_logical_type(field_type: pa.DataType) -> str:
        if pa.types.is_string(field_type) or pa.types.is_large_string(field_type):
            return "VARCHAR"
        if pa.types.is_boolean(field_type):
            return "BOOLEAN"
        if pa.types.is_integer(field_type):
            return "BIGINT"
        if pa.types.is_floating(field_type):
            return "DOUBLE"
        if pa.types.is_date(field_type):
            return "DATE"
        if pa.types.is_timestamp(field_type):
            return "TIMESTAMP"
        if pa.types.is_time(field_type):
            return "TIME"
        if pa.types.is_duration(field_type):
            return "DURATION"
        if pa.types.is_decimal(field_type):
            return "DECIMAL"
        if pa.types.is_binary(field_type) or pa.types.is_large_binary(field_type):
            return "BINARY"
        if pa.types.is_nested(field_type):
            return "NESTED"
        return "OPAQUE"

    def _finish_raw_pipeline(
        self,
        connection: duckdb.DuckDBPyConnection,
        raw_parquet_path: Path,
        typed_parquet_path: Path,
        headers: tuple[str, ...],
        column_ids: tuple[str, ...],
        dialect: dict[str, Any],
        context: CheckpointContext,
    ) -> ConversionReport:
        raw_fields = connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(raw_parquet_path)]
        ).fetchall()
        if len(raw_fields) == 0 or len(raw_fields) != len(headers):
            raise ValueError("Source fields and Raw Text Parquet columns do not match.")
        self._report_phase(context, "schema_census")
        census = self._census(connection, raw_parquet_path, headers, column_ids, context)
        schema = self._propose_schema(headers, column_ids, census)
        row_count = int(census["row_count"])
        select_list = ", ".join(self._typed_expression(item) for item in schema)
        typed_copy = (
            f"COPY (SELECT {select_list} FROM read_parquet(?) ) TO "
            f"{self._sql_string(self._sql_path(typed_parquet_path))} "
            "(FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        self._report_phase(context, "typed_parquet_writing")
        self._interruptibly(
            connection,
            lambda: connection.execute(typed_copy, [str(raw_parquet_path)]),
            context,
        )
        self._report_phase(context, "profiling")
        profile = self._profile(connection, typed_parquet_path, schema, row_count, context)
        return ConversionReport(
            schema=schema,
            row_count=row_count,
            source_headers=headers,
            dialect=dialect,
            profile=profile,
        )

    def _connect(self, temp_directory: Path) -> duckdb.DuckDBPyConnection:
        connection = duckdb.connect(database=":memory:")
        connection.execute(f"SET memory_limit = {self._sql_string(self.memory_limit)}")
        connection.execute(f"SET threads = {self.threads}")
        connection.execute("SET preserve_insertion_order = true")
        connection.execute(
            "SET temp_directory = " + self._sql_string(self._sql_path(temp_directory))
        )
        connection.execute(
            "SET max_temp_directory_size = "
            + self._sql_string(self._size_setting(self.temp_directory_limit_bytes))
        )
        return connection

    @staticmethod
    def _report_phase(context: CheckpointContext, phase: str) -> None:
        reporter = getattr(context, "report_phase", None)
        if callable(reporter):
            reporter(phase)

    def _scan_ndjson(
        self, source_path: Path, context: CheckpointContext
    ) -> tuple[tuple[str, ...], int]:
        headers: dict[str, None] = {}
        row_count = 0
        bytes_seen = 0
        with source_path.open("rb") as stream:
            while line := stream.readline(_NDJSON_MAX_RECORD_BYTES + 1):
                if len(line) > _NDJSON_MAX_RECORD_BYTES:
                    raise ValueError("An NDJSON record exceeds the bounded record size.")
                bytes_seen += len(line)
                row_count += 1
                values = self._parse_ndjson_record(line, first_record=row_count == 1)
                for name in values:
                    headers.setdefault(name, None)
                if row_count % 4096 == 0:
                    context.checkpoint()
                    context.report(
                        JobProgress(
                            stage="validating",
                            completed=bytes_seen,
                            total=source_path.stat().st_size,
                            unit="bytes",
                        )
                    )
        return tuple(headers), row_count

    @classmethod
    def _parse_ndjson_record(cls, line: bytes, *, first_record: bool) -> dict[str, Any]:
        try:
            text = line.decode("utf-8-sig" if first_record else "utf-8").rstrip("\r\n")
        except UnicodeDecodeError:
            raise ValueError("NDJSON input must be valid UTF-8.") from None
        if not text.strip():
            raise ValueError("NDJSON input contains an empty record.")

        def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("NDJSON objects must not contain duplicate keys.")
                result[key] = value
            return result

        try:
            value = json.loads(
                text,
                object_pairs_hook=object_pairs,
                parse_int=_JsonNumber,
                parse_float=_JsonNumber,
                parse_constant=lambda _value: (_ for _ in ()).throw(
                    ValueError("Non-finite JSON numbers are invalid.")
                ),
            )
        except (json.JSONDecodeError, ValueError, RecursionError):
            raise ValueError("NDJSON contains an invalid JSON record.") from None
        if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
            raise ValueError("Each NDJSON record must be a JSON object.")
        return value

    def _write_ndjson_raw(
        self,
        source_path: Path,
        raw_parquet_path: Path,
        headers: tuple[str, ...],
        column_ids: tuple[str, ...],
        context: CheckpointContext,
    ) -> None:
        raw_parquet_path.parent.mkdir(parents=True, exist_ok=True)
        arrow_schema = pa.schema([pa.field(column_id, pa.string()) for column_id in column_ids])
        index_by_name = {name: index for index, name in enumerate(headers)}
        row_batch: list[list[str | None]] = []
        batch_bytes = 0
        record_count = 0

        def flush(writer: pq.ParquetWriter) -> None:
            nonlocal batch_bytes
            if not row_batch:
                return
            arrays = [
                pa.array([row[index] for row in row_batch], type=pa.string())
                for index in range(len(column_ids))
            ]
            writer.write_table(pa.Table.from_arrays(arrays, schema=arrow_schema))
            row_batch.clear()
            batch_bytes = 0

        with pq.ParquetWriter(raw_parquet_path, arrow_schema, compression="zstd") as writer:
            with source_path.open("rb") as stream:
                while line := stream.readline(_NDJSON_MAX_RECORD_BYTES + 1):
                    if len(line) > _NDJSON_MAX_RECORD_BYTES:
                        raise ValueError("An NDJSON record exceeds the bounded record size.")
                    values = self._parse_ndjson_record(line, first_record=record_count == 0)
                    row: list[str | None] = [None] * len(column_ids)
                    for name, value in values.items():
                        row[index_by_name[name]] = self._ndjson_text(value)
                    row_batch.append(row)
                    batch_bytes += sum(len(value.encode("utf-8")) for value in row if value)
                    record_count += 1
                    if batch_bytes >= _NDJSON_BATCH_BYTES or len(row_batch) >= 8192:
                        flush(writer)
                    if record_count % 4096 == 0:
                        context.checkpoint()
                        context.report(
                            JobProgress(
                                stage="converting",
                                completed=stream.tell(),
                                total=source_path.stat().st_size,
                                unit="bytes",
                            )
                        )
            flush(writer)

    @classmethod
    def _verify_ndjson_raw_identity(
        cls,
        source_path: Path,
        raw_parquet_path: Path,
        headers: tuple[str, ...],
        column_ids: tuple[str, ...],
        expected_rows: int,
        context: CheckpointContext,
    ) -> None:
        index_by_name = {name: index for index, name in enumerate(headers)}
        parquet = pq.ParquetFile(raw_parquet_path)
        decoded = 0
        with source_path.open("rb") as stream:
            first_record = True
            for batch in parquet.iter_batches(batch_size=16):
                for parquet_row in batch.to_pylist():
                    line = stream.readline(_NDJSON_MAX_RECORD_BYTES + 1)
                    if not line or len(line) > _NDJSON_MAX_RECORD_BYTES:
                        raise ValueError("Raw Text Parquet row count differs from NDJSON input.")
                    values = cls._parse_ndjson_record(line, first_record=first_record)
                    first_record = False
                    expected: list[str | None] = [None] * len(column_ids)
                    for name, value in values.items():
                        expected[index_by_name[name]] = cls._ndjson_text(value)
                    if [parquet_row[column_id] for column_id in column_ids] != expected:
                        raise ValueError("Raw Text Parquet values differ from NDJSON input.")
                    decoded += 1
                    if decoded % 4096 == 0:
                        context.checkpoint()
            if stream.read(1):
                raise ValueError("Raw Text Parquet row count differs from NDJSON input.")
        if decoded != expected_rows:
            raise ValueError("Raw Text Parquet row count differs from NDJSON input.")

    @classmethod
    def _ndjson_text(cls, value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, _JsonNumber):
            return str(value)
        if isinstance(value, str):
            return value
        return cls._compact_json(value)

    @classmethod
    def _compact_json(cls, value: Any) -> str:
        if value is None:
            return "null"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, _JsonNumber):
            return str(value)
        if isinstance(value, str):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if isinstance(value, list):
            return "[" + ",".join(cls._compact_json(item) for item in value) + "]"
        if isinstance(value, dict):
            return (
                "{"
                + ",".join(
                    json.dumps(key, ensure_ascii=False) + ":" + cls._compact_json(item)
                    for key, item in value.items()
                )
                + "}"
            )
        raise ValueError("NDJSON contains an unsupported JSON value.")

    @staticmethod
    def _dialect_and_header(
        source_path: Path, sniff: tuple[Any, ...]
    ) -> tuple[dict[str, Any], tuple[str, ...], tuple[str, ...]]:
        delimiter = DuckDBConversionEngine._empty_option(sniff[0])
        quote = DuckDBConversionEngine._empty_option(sniff[1])
        escape = DuckDBConversionEngine._empty_option(sniff[2])
        newline = DuckDBConversionEngine._empty_option(sniff[3]) or "\r\n"
        comment = DuckDBConversionEngine._empty_option(sniff[4])
        detected_skip_rows = int(sniff[5])
        # DuckDB may suggest skipping malformed preamble records. Never apply that
        # suggestion automatically; strict parsing must account for every row.
        skip_rows = 0
        has_header = bool(sniff[6])
        sniff_columns = sniff[7]
        if not isinstance(sniff_columns, list) or not sniff_columns:
            raise ValueError("CSV dialect detection found no columns.")
        aliases = tuple(f"column_{index + 1:06d}" for index in range(len(sniff_columns)))
        header_values: tuple[str, ...]
        if has_header:
            quote_char = quote or None
            # DuckDB reports the quote character as its escape character for
            # doubled-quote CSV fields. Python's csv module handles that form
            # with doublequote=True, not by also treating the quote as an
            # escapechar.
            python_escape_char = (
                None if quote_char is not None and escape == quote else escape or None
            )
            with source_path.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(
                    stream,
                    delimiter=delimiter,
                    quotechar=quote_char,
                    escapechar=python_escape_char,
                    doublequote=True,
                    strict=True,
                )
                for _ in range(skip_rows):
                    next(reader, None)
                header = next(reader, None)
            if header is None or len(header) != len(aliases):
                raise ValueError("CSV header could not be mapped to detected column positions.")
            header_values = tuple(header)
        else:
            header_values = tuple(str(column.get("name", "")) for column in sniff_columns)
            if len(header_values) != len(aliases):
                raise ValueError("CSV columns could not be mapped to detected positions.")
        return (
            {
                "delimiter": delimiter,
                "quote": quote,
                "escape": escape,
                "newline": newline,
                "skip_rows": skip_rows,
                "detector_suggested_skip_rows": detected_skip_rows,
                "comment": comment,
                "header": has_header,
                "null_token": r"\N",
                "encoding": "utf-8-sig",
                "sample_size": 20480,
            },
            header_values,
            aliases,
        )

    @staticmethod
    def _empty_option(value: Any) -> str:
        return "" if value in (None, "(empty)") else str(value)

    def _census(
        self,
        connection: duckdb.DuckDBPyConnection,
        raw_path: Path,
        headers: tuple[str, ...],
        column_ids: tuple[str, ...],
        context: CheckpointContext,
    ) -> dict[str, int]:
        expressions = ["COUNT(*) AS row_count"]
        aliases: list[tuple[int, str]] = []
        for index, column_id in enumerate(column_ids):
            identifier = self._quote_identifier(column_id)
            fields = (
                ("nulls", f"{identifier} IS NULL"),
                ("empties", f"{identifier} = ''"),
                ("nonempty", f"{identifier} IS NOT NULL AND {identifier} != ''"),
                (
                    "integer_conflicts",
                    f"{identifier} IS NOT NULL AND {identifier} != '' AND "
                    f"(NOT regexp_full_match({identifier}, {self._sql_string(_INTEGER_PATTERN)}) "
                    f"OR TRY_CAST({identifier} AS BIGINT) IS NULL)",
                ),
                (
                    "double_conflicts",
                    f"{identifier} IS NOT NULL AND {identifier} != '' AND "
                    f"(NOT regexp_full_match({identifier}, {self._sql_string(_DECIMAL_PATTERN)}) "
                    f"OR TRY_CAST({identifier} AS DOUBLE) IS NULL)",
                ),
                (
                    "boolean_conflicts",
                    f"{identifier} IS NOT NULL AND {identifier} != '' AND "
                    f"LOWER({identifier}) NOT IN ('true', 'false')",
                ),
                (
                    "date_conflicts",
                    f"{identifier} IS NOT NULL AND {identifier} != '' AND "
                    f"(NOT regexp_full_match({identifier}, {self._sql_string(_DATE_PATTERN)}) "
                    f"OR TRY_CAST({identifier} AS DATE) IS NULL)",
                ),
            )
            for suffix, predicate in fields:
                alias = f"c{index}_{suffix}"
                expressions.append(f"COUNT(*) FILTER (WHERE {predicate}) AS {alias}")
                aliases.append((index, suffix))
        query = "SELECT " + ", ".join(expressions) + " FROM read_parquet(?)"
        context.checkpoint()
        row = self._interruptibly(
            connection,
            lambda: connection.execute(query, [str(raw_path)]).fetchone(),
            context,
        )
        if row is None:
            raise ValueError("The full-data schema census returned no result.")
        result = {"row_count": int(row[0])}
        for result_index, (index, suffix) in enumerate(aliases, start=1):
            result[f"c{index}_{suffix}"] = int(row[result_index])
        # Retain column names in the schema proposal rather than interpolating them into SQL.
        del headers
        return result

    @staticmethod
    def _verify_raw_text_identity(
        connection: duckdb.DuckDBPyConnection,
        reader_sql: str,
        reader_parameters: list[Any],
        raw_path: Path,
        context: CheckpointContext,
    ) -> None:
        source_cursor = connection.cursor()
        raw_cursor = connection.cursor()
        source_cursor.execute(reader_sql, reader_parameters)
        raw_cursor.execute("SELECT * FROM read_parquet(?)", [str(raw_path)])
        rows_seen = 0
        while True:
            source_batch = source_cursor.fetchmany(8192)
            raw_batch = raw_cursor.fetchmany(8192)
            if source_batch != raw_batch:
                raise ValueError("Raw Text Parquet values differ from parsed source values.")
            if not source_batch:
                return
            rows_seen += len(source_batch)
            if rows_seen % 65_536 == 0:
                context.checkpoint()

    @staticmethod
    def _propose_schema(
        headers: tuple[str, ...], column_ids: tuple[str, ...], census: dict[str, int]
    ) -> tuple[ColumnSchema, ...]:
        proposed: list[ColumnSchema] = []
        for index, (name, column_id) in enumerate(zip(headers, column_ids, strict=True)):
            empty_count = census[f"c{index}_empties"]
            nonempty = census[f"c{index}_nonempty"]
            candidate_conflicts: dict[LogicalType, int] = {
                "BIGINT": census[f"c{index}_integer_conflicts"],
                "DOUBLE": census[f"c{index}_double_conflicts"],
                "BOOLEAN": census[f"c{index}_boolean_conflicts"],
                "DATE": census[f"c{index}_date_conflicts"],
            }
            inference: Inference
            if _IDENTIFIER_HINT.search(name):
                logical_type: LogicalType = "VARCHAR"
                inference = "identifier_preserved"
                conflicts = 0
            elif nonempty == 0:
                logical_type = "VARCHAR"
                inference = "text_fallback"
                conflicts = 0
            else:
                compatible = [
                    (candidate, count)
                    for candidate, count in candidate_conflicts.items()
                    if count == 0
                ]
                if compatible and empty_count == 0:
                    logical_type = compatible[0][0]  # conservative candidate order is fixed above
                    inference = "full_data_census"
                    conflicts = 0
                else:
                    logical_type = "VARCHAR"
                    inference = "text_fallback"
                    best_conflicts = min(candidate_conflicts.values())
                    best_compatible_count = nonempty - best_conflicts
                    conflicts = best_conflicts if best_compatible_count > 0 else 0
            proposed.append(
                ColumnSchema(
                    position=index,
                    column_id=column_id,
                    name=name,
                    logical_type=logical_type,
                    null_count=census[f"c{index}_nulls"],
                    empty_string_count=empty_count,
                    type_conflict_count=conflicts,
                    inference=inference,
                )
            )
        return tuple(proposed)

    def _typed_expression(self, column: ColumnSchema) -> str:
        identifier = self._quote_identifier(column.column_id)
        if column.logical_type == "VARCHAR":
            expression = identifier
        else:
            expression = f"CAST({identifier} AS {column.logical_type})"
        return f"{expression} AS {identifier}"

    def _profile(
        self,
        connection: duckdb.DuckDBPyConnection,
        typed_path: Path,
        schema: tuple[ColumnSchema, ...],
        row_count: int,
        context: CheckpointContext,
    ) -> dict[str, Any]:
        expressions: list[str] = []
        positions: dict[str, int] = {}

        def add_expression(alias: str, expression: str) -> None:
            positions[alias] = len(expressions)
            expressions.append(f"{expression} AS {alias}")

        for index, column in enumerate(schema):
            name = self._quote_identifier(column.column_id)
            add_expression(f"c{index}_nulls", f"COUNT(*) FILTER (WHERE {name} IS NULL)")
            add_expression(f"c{index}_distinct", f"approx_count_distinct({name})")
            if column.logical_type in {"BIGINT", "DOUBLE"}:
                add_expression(f"c{index}_min", f"MIN({name})")
                add_expression(f"c{index}_max", f"MAX({name})")
                add_expression(f"c{index}_mean", f"AVG(CAST({name} AS DOUBLE))")
                add_expression(f"c{index}_stddev", f"STDDEV_SAMP(CAST({name} AS DOUBLE))")
            elif column.logical_type == "VARCHAR":
                add_expression(
                    f"c{index}_min_length",
                    f"MIN(LENGTH({name})) FILTER (WHERE {name} IS NOT NULL)",
                )
                add_expression(
                    f"c{index}_max_length",
                    f"MAX(LENGTH({name})) FILTER (WHERE {name} IS NOT NULL)",
                )
                add_expression(
                    f"c{index}_mean_length",
                    f"AVG(LENGTH({name})) FILTER (WHERE {name} IS NOT NULL)",
                )
        query = "SELECT " + ", ".join(expressions) + " FROM read_parquet(?)"
        profile_row = self._interruptibly(
            connection, lambda: connection.execute(query, [str(typed_path)]).fetchone(), context
        )
        if profile_row is None:
            raise ValueError("The Dataset Profile query returned no result.")
        columns: list[dict[str, Any]] = []
        warnings: list[str] = []
        for index, column in enumerate(schema):
            null_count = int(profile_row[positions[f"c{index}_nulls"]])
            distinct = int(profile_row[positions[f"c{index}_distinct"]] or 0)
            metric: dict[str, Any] = {
                "column_id": column.column_id,
                "name": column.name,
                "position": column.position,
                "logical_type": column.logical_type,
                "null_count": {"value": null_count, "accuracy": "exact"},
                "null_percentage": {
                    "value": (null_count * 100.0 / row_count) if row_count else 0.0,
                    "accuracy": "exact",
                },
                "empty_string_count": {"value": column.empty_string_count, "accuracy": "exact"},
                "distinct_count": {"value": distinct, "accuracy": "approximate"},
                "inference": column.inference,
                "type_conflict_count": {"value": column.type_conflict_count, "accuracy": "exact"},
                "warnings": [],
            }
            if column.type_conflict_count:
                metric["warnings"].append("MIXED_TYPE_VALUES_PRESERVED_AS_TEXT")
                warnings.append("MIXED_TYPE_VALUES_PRESERVED_AS_TEXT")
            if row_count > 0 and distinct == 1:
                metric["warnings"].append("POSSIBLY_CONSTANT_COLUMN_APPROXIMATE")
            if column.logical_type in {"BIGINT", "DOUBLE"}:
                metric["numeric_summary"] = {
                    key: {
                        "value": self._json_value(profile_row[positions[f"c{index}_{suffix}"]]),
                        "accuracy": "exact" if suffix in {"min", "max"} else "approximate",
                    }
                    for key, suffix in (
                        ("min", "min"),
                        ("max", "max"),
                        ("mean", "mean"),
                        ("standard_deviation", "stddev"),
                    )
                }
            elif column.logical_type == "VARCHAR":
                metric["string_length"] = {
                    key: {
                        "value": self._json_value(profile_row[positions[f"c{index}_{suffix}"]]),
                        "accuracy": "exact" if suffix != "mean_length" else "approximate",
                    }
                    for key, suffix in (
                        ("min", "min_length"),
                        ("max", "max_length"),
                        ("mean", "mean_length"),
                    )
                }
            columns.append(metric)
        return {
            "schema_version": 1,
            "row_count": {"value": row_count, "accuracy": "exact"},
            "column_count": len(schema),
            "columns": columns,
            "quality": {
                "warnings": sorted(set(warnings)),
                "duplicate_rows": {"status": "not_computed", "accuracy": "not_applicable"},
            },
        }

    @staticmethod
    def validate_parquet(
        path: Path, schema: tuple[ColumnSchema, ...] | None = None
    ) -> tuple[int, tuple[dict[str, str], ...]]:
        parquet = pq.ParquetFile(path)
        arrow_schema = parquet.schema_arrow
        if schema is not None:
            expected_types = {
                "VARCHAR": pa.string(),
                "BIGINT": pa.int64(),
                "DOUBLE": pa.float64(),
                "BOOLEAN": pa.bool_(),
                "DATE": pa.date32(),
            }
            expected_names = [column.column_id for column in schema]
            if arrow_schema.names != expected_names:
                raise ValueError("Parquet field identities do not match the conversion schema.")
            for column in schema:
                if arrow_schema.field(column.column_id).type != expected_types[column.logical_type]:
                    raise ValueError("Parquet field type does not match the conversion schema.")
        decoded_rows = 0
        for batch in parquet.iter_batches(batch_size=8192):
            decoded_rows += batch.num_rows
        if decoded_rows != parquet.metadata.num_rows:
            raise ValueError("Full Parquet decoding returned an inconsistent row count.")
        return decoded_rows, tuple(
            {"name": field.name, "type": str(field.type)} for field in arrow_schema
        )

    @staticmethod
    def _json_value(value: Any) -> Any:
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        return str(value)

    @staticmethod
    def _quote_identifier(identifier: str) -> str:
        return '"' + identifier.replace('"', '""') + '"'

    @staticmethod
    def _sql_string(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    @staticmethod
    def _sql_path(path: Path) -> str:
        return str(path.resolve()).replace("\\", "/")

    @staticmethod
    def _size_setting(value: int) -> str:
        if value % (1024 * 1024) == 0:
            return f"{value // (1024 * 1024)}MB"
        return f"{value}B"

    @staticmethod
    def _interruptibly(
        connection: duckdb.DuckDBPyConnection,
        operation: Any,
        context: CheckpointContext,
    ) -> Any:
        stopped = threading.Event()
        interrupted = threading.Event()

        def monitor() -> None:
            while not stopped.wait(0.25):
                if context.service.is_cancel_requested(context.job.id, context.job.fencing_token):
                    interrupted.set()
                    connection.interrupt()
                    return

        thread = threading.Thread(target=monitor, name="duckdb-cancel-monitor", daemon=True)
        thread.start()
        try:
            result = operation()
        except Exception:
            if interrupted.is_set():
                context.checkpoint()
            raise
        finally:
            stopped.set()
            thread.join(timeout=1)
        if interrupted.is_set():
            context.checkpoint()
        return result
