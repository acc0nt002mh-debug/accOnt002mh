from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_LOCAL_HOST_AUTHORITIES = frozenset({"localhost", "127.0.0.1", "[::1]"})
_ROOT_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_IMPORT_ROOT_SEPARATOR = ";"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="XADB_",
        case_sensitive=False,
        extra="ignore",
    )

    env: Literal["dev", "prod"] = "dev"
    host: str = "127.0.0.1"
    port: int = Field(default=18441, ge=1, le=65535)
    api_version: str = "1.0"
    max_upload_bytes: int = Field(default=50_000_000, gt=0)
    sync_import_max_bytes: int = Field(default=50_000_000, gt=0)
    max_source_file_bytes: int = Field(default=4_294_967_296, gt=0)
    conversion_memory_limit: str = "2GB"
    conversion_temp_directory_limit_bytes: int = Field(default=10_737_418_240, gt=0)
    conversion_threads: int = Field(default=2, ge=1, le=4)
    minimum_free_disk_bytes: int = Field(default=2_147_483_648, ge=0)
    upload_chunk_bytes: int = Field(default=16_777_216, ge=1_048_576, le=64_000_000)
    upload_session_ttl_hours: int = Field(default=24, ge=1, le=168)
    max_active_upload_sessions: int = Field(default=1, ge=1, le=4)
    max_active_uploads_per_project: int = Field(default=1, ge=1, le=2)
    project_storage_budget_bytes: int = Field(default=21_474_836_480, gt=0)
    workspace_storage_budget_bytes: int = Field(default=107_374_182_400, gt=0)
    max_rows_page: int = Field(default=1000, gt=0)
    sniff_sample_rows: int = Field(default=20_480, gt=0)
    workspace_dir: Path = Path("data")
    allowed_hosts: str | None = None
    allowed_origins: str | None = None
    import_roots: Annotated[dict[str, str], NoDecode] = Field(default_factory=dict)

    @field_validator("host")
    @classmethod
    def require_loopback_host(cls, value: str) -> str:
        try:
            address = ipaddress.ip_address(value)
        except ValueError as exc:
            raise ValueError("HOST must be the loopback literal 127.0.0.1 or ::1") from exc
        if not address.is_loopback or str(address) != value:
            raise ValueError("HOST must be the loopback literal 127.0.0.1 or ::1")
        return value

    @field_validator("import_roots", mode="before")
    @classmethod
    def parse_import_roots(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return value
        if not isinstance(value, str):
            return value
        if not value.strip():
            return {}

        roots: dict[str, str] = {}
        for raw_pair in value.split(_IMPORT_ROOT_SEPARATOR):
            pair = raw_pair.strip()
            if not pair:
                raise ValueError("IMPORT_ROOTS must contain non-empty id=path pairs")
            root_id, separator, path = pair.partition("=")
            root_id = root_id.strip()
            path = path.strip()
            if not separator or not root_id or not path:
                raise ValueError("IMPORT_ROOTS must contain non-empty id=path pairs")
            if root_id in roots:
                raise ValueError("IMPORT_ROOTS must not contain duplicate IDs")
            roots[root_id] = path
        return roots

    @field_validator("import_roots")
    @classmethod
    def validate_import_root_ids(cls, value: dict[str, str]) -> dict[str, str]:
        for root_id, path in value.items():
            if not _ROOT_ID.fullmatch(root_id):
                raise ValueError("import root IDs must use lowercase letters, digits, '_' or '-'")
            if not path.strip():
                raise ValueError("import root paths must not be empty")
        return value

    @model_validator(mode="after")
    def validate_local_allowlists(self) -> Self:
        valid_hosts = {f"{host}:{self.port}" for host in _LOCAL_HOST_AUTHORITIES}
        if any(host.casefold() not in valid_hosts for host in self.host_allowlist):
            raise ValueError("ALLOWED_HOSTS may contain only exact loopback authorities on PORT")

        for origin in self.origin_allowlist:
            parsed = urlsplit(origin)
            try:
                origin_port = parsed.port
            except ValueError as exc:
                raise ValueError("ALLOWED_ORIGINS contains a malformed port") from exc
            if (
                parsed.scheme != "http"
                or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
                or origin_port is None
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("ALLOWED_ORIGINS may contain only explicit local HTTP origins")
        return self

    @property
    def host_allowlist(self) -> tuple[str, ...]:
        if self.allowed_hosts is None:
            return tuple(f"{host}:{self.port}" for host in ("localhost", "127.0.0.1", "[::1]"))
        return tuple(
            item.strip().casefold() for item in self.allowed_hosts.split(",") if item.strip()
        )

    @property
    def origin_allowlist(self) -> tuple[str, ...]:
        if self.allowed_origins is not None:
            return tuple(
                item.strip().casefold() for item in self.allowed_origins.split(",") if item.strip()
            )
        if self.env == "dev":
            return ("http://127.0.0.1:5262",)
        host = f"[{self.host}]" if ":" in self.host else self.host
        return (f"http://{host}:{self.port}",)
