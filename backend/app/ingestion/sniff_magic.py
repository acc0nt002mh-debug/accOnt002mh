from __future__ import annotations

from pathlib import Path

from app.ingestion.models import SourceFormat

_EXTENSION_FORMATS: dict[str, SourceFormat] = {
    ".csv": "csv",
    ".tsv": "tsv",
    ".ndjson": "ndjson",
    ".jsonl": "ndjson",
}
_PARQUET_MAGIC = b"PAR1"
_KNOWN_UNSUPPORTED_MAGIC = (b"PK\x03\x04", b"%PDF-", b"\xd0\xcf\x11\xe0")


class UnsupportedSourceFormatError(ValueError):
    pass


def detect_source_format(filename: str, path: Path) -> SourceFormat:
    """Recognize a supported extension or Parquet signature without parsing contents."""
    extension = Path(filename).suffix.casefold()
    size = path.stat().st_size
    with path.open("rb") as source:
        prefix = source.read(8)
        suffix = b""
        if size >= len(_PARQUET_MAGIC):
            source.seek(-len(_PARQUET_MAGIC), 2)
            suffix = source.read(len(_PARQUET_MAGIC))

    if prefix.startswith(_PARQUET_MAGIC) and suffix == _PARQUET_MAGIC:
        return "parquet"
    if extension == ".parquet":
        raise UnsupportedSourceFormatError("The file does not have a valid Parquet signature.")
    if extension in {".xlsx", ".xls"} or any(
        prefix.startswith(signature) for signature in _KNOWN_UNSUPPORTED_MAGIC
    ):
        raise UnsupportedSourceFormatError("The file format is not supported for source intake.")
    detected = _EXTENSION_FORMATS.get(extension)
    if detected is None:
        raise UnsupportedSourceFormatError("The file extension is not supported for source intake.")
    return detected
