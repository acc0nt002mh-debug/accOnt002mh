from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.datasets.conversion import DuckDBConversionEngine
from app.jobs.models import JobProgress


def _sniff(path: Path) -> tuple[Any, ...]:
    connection = duckdb.connect(":memory:")
    try:
        result = connection.execute(
            "SELECT * FROM sniff_csv(?, sample_size = 20480)", [str(path)]
        ).fetchone()
    finally:
        connection.close()
    assert result is not None
    return result


class _CheckpointContext:
    def __init__(self) -> None:
        self.progress: list[JobProgress] = []

    def checkpoint(self) -> None:
        return

    def report(self, progress: JobProgress) -> None:
        self.progress.append(progress)


def test_doubled_quote_header_uses_python_doublequote_semantics(tmp_path: Path) -> None:
    source = tmp_path / "doubled-quotes.csv"
    source.write_bytes(b'"first","say ""hello"""\n"one","two"\n')
    sniff = _sniff(source)
    assert sniff[1] == sniff[2] == '"'

    dialect, headers, _ = DuckDBConversionEngine._dialect_and_header(source, sniff)

    assert dialect["escape"] == '"'  # Preserve DuckDB's reported metadata.
    assert headers == ("first", 'say "hello"')


def test_distinct_escape_character_is_preserved(tmp_path: Path) -> None:
    source = tmp_path / "backslash-escape.csv"
    source.write_bytes(b'"first","say \\"hello\\""\n"one","two"\n')
    sniff = _sniff(source)
    assert sniff[1] == '"'
    assert sniff[2] == "\\"

    dialect, headers, _ = DuckDBConversionEngine._dialect_and_header(source, sniff)

    assert dialect["escape"] == "\\"
    assert headers == ("first", 'say "hello"')


def test_header_reader_remains_strict_for_malformed_quoted_input(tmp_path: Path) -> None:
    valid = tmp_path / "quoted-dialect.csv"
    valid.write_bytes(b'"first","second"\n"one","two"\n')
    quoted_sniff = _sniff(valid)
    assert quoted_sniff[1] == '"'
    assert quoted_sniff[2] == "(empty)"

    malformed = tmp_path / "malformed-quoted-header.csv"
    malformed.write_bytes(b'first,"unterminated\nalpha,beta\n')

    with pytest.raises(csv.Error):
        DuckDBConversionEngine._dialect_and_header(malformed, quoted_sniff)


@pytest.mark.parametrize(
    ("content", "expected_rows"),
    [
        (b"name,value\nalpha,one\nbeta,two\n", 2),
        (b"name,value\n\nalpha,one\n\nbeta,two\n", 2),
        (b"\xef\xbb\xbfname,value\r\nalpha,one\r\nbeta,two\r\n", 2),
        (b'name,value\nalpha,"contains, delimiter"\n', 1),
        (b'name,value\nalpha,"line one\nline two"\n', 1),
        (b'name,value\nalpha,"say ""hello"""\n', 1),
        (b'"name","value"\nalpha,"say \\"hello\\""\n', 1),
        (b"name\tvalue\nalpha\tone\nbeta\ttwo\n", 2),
    ],
    ids=[
        "normal-lf",
        "blank-lines",
        "bom-crlf",
        "quoted-delimiter",
        "quoted-multiline",
        "doubled-quote",
        "distinct-escape",
        "tsv",
    ],
)
def test_independent_csv_census_counts_logical_records(
    tmp_path: Path, content: bytes, expected_rows: int
) -> None:
    source = tmp_path / "synthetic.csv"
    source.write_bytes(content)
    dialect, _headers, column_ids = DuckDBConversionEngine._dialect_and_header(
        source, _sniff(source)
    )

    row_count = DuckDBConversionEngine._count_csv_data_records(
        source, dialect, len(column_ids), _CheckpointContext()
    )

    assert row_count == expected_rows


def test_independent_csv_census_skips_comments_but_not_comment_text_in_quotes(
    tmp_path: Path,
) -> None:
    source = tmp_path / "comments.csv"
    source.write_bytes(
        b"name,value\n"
        b"# ignored comment\n"
        b'alpha,"first line\n# quoted content\nlast line"\n'
        b"# second ignored comment\n"
        b"beta,two\n"
    )
    sniff = _sniff(source)
    assert sniff[4] == "#"
    dialect, _headers, column_ids = DuckDBConversionEngine._dialect_and_header(source, sniff)

    row_count = DuckDBConversionEngine._count_csv_data_records(
        source, dialect, len(column_ids), _CheckpointContext()
    )

    assert row_count == 2


def test_independent_csv_census_rejects_unclosed_quote_and_inconsistent_width(
    tmp_path: Path,
) -> None:
    valid = tmp_path / "valid.csv"
    valid.write_bytes(b'"first","second"\nalpha,beta\n')
    dialect, _headers, column_ids = DuckDBConversionEngine._dialect_and_header(valid, _sniff(valid))
    malformed = tmp_path / "malformed.csv"
    malformed.write_bytes(b'first,second\nalpha,"unclosed\n')

    with pytest.raises(ValueError, match="incomplete quoted"):
        DuckDBConversionEngine._count_csv_data_records(
            malformed, dialect, len(column_ids), _CheckpointContext()
        )

    wrong_width = tmp_path / "wrong-width.csv"
    wrong_width.write_bytes(b"first,second\nalpha,beta,extra\n")
    with pytest.raises(ValueError, match="inconsistent field count"):
        DuckDBConversionEngine._count_csv_data_records(
            wrong_width, dialect, len(column_ids), _CheckpointContext()
        )


def test_independent_census_detects_nonzero_subset_accepted_by_same_reader_replay(
    tmp_path: Path,
) -> None:
    source = tmp_path / "partial.csv"
    source.write_bytes(b"id,value\n1,one\n2,two\n3,three\n")
    dialect, _headers, column_ids = DuckDBConversionEngine._dialect_and_header(
        source, _sniff(source)
    )
    aliases = {column_id: "VARCHAR" for column_id in column_ids}
    # Simulate a shared, incorrect reader option that skips one source record.
    reader_sql = """SELECT * FROM read_csv(
        ?, auto_detect = false, delim = ?, quote = ?, escape = ?, skip = ?,
        comment = ?, header = ?, columns = ?, nullstr = ?,
        strict_mode = true, ignore_errors = false
    )"""
    reader_parameters = [
        str(source),
        dialect["delimiter"],
        dialect["quote"],
        dialect["escape"],
        1,
        dialect["comment"],
        dialect["header"],
        aliases,
        r"\N",
    ]
    raw_path = tmp_path / "partial.parquet"
    connection = duckdb.connect(":memory:")
    try:
        connection.execute(
            "COPY (" + reader_sql + ") TO ? (FORMAT PARQUET)",
            [*reader_parameters, str(raw_path)],
        )
        DuckDBConversionEngine._verify_raw_text_identity(
            connection, reader_sql, reader_parameters, raw_path, _CheckpointContext()
        )
    finally:
        connection.close()

    raw_rows = pq.read_metadata(raw_path).num_rows
    assert raw_rows == 2
    with pytest.raises(ValueError, match="Independent CSV logical-record count"):
        DuckDBConversionEngine._verify_csv_record_count(
            source, dialect, len(column_ids), raw_rows, _CheckpointContext()
        )


def test_independent_census_rejects_a_nonzero_raw_parquet_subset(tmp_path: Path) -> None:
    source = tmp_path / "subset.csv"
    source.write_bytes(b"id,value\n1,one\n2,two\n3,three\n")
    dialect, _headers, column_ids = DuckDBConversionEngine._dialect_and_header(
        source, _sniff(source)
    )
    raw_path = tmp_path / "subset.parquet"
    pq.write_table(
        pa.table({"column_000001": ["1", "2"], "column_000002": ["one", "two"]}),
        raw_path,
    )

    with pytest.raises(ValueError, match="Independent CSV logical-record count"):
        DuckDBConversionEngine._verify_csv_record_count(
            source,
            dialect,
            len(column_ids),
            pq.read_metadata(raw_path).num_rows,
            _CheckpointContext(),
        )


def test_detected_preamble_is_not_silently_skipped(tmp_path: Path) -> None:
    source = tmp_path / "preamble.csv"
    source.write_bytes(b"preamble\nfirst,second\nalpha,beta\n")
    sniff = _sniff(source)
    assert int(sniff[5]) > 0

    with pytest.raises(ValueError, match="header could not be mapped"):
        DuckDBConversionEngine._dialect_and_header(source, sniff)
