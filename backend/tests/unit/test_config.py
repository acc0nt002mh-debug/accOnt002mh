import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "localhost"])
def test_non_loopback_or_non_literal_bind_hosts_are_rejected(host: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, host=host)


def test_invalid_port_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, port=0)


def test_production_allowlists_derive_from_loopback_host_and_fixed_port() -> None:
    settings = Settings(_env_file=None, env="prod", host="::1", port=8123)

    assert settings.host_allowlist == (
        "localhost:8123",
        "127.0.0.1:8123",
        "[::1]:8123",
    )
    assert settings.origin_allowlist == ("http://[::1]:8123",)


def test_environment_prefix_configures_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XADB_ENV", "prod")
    monkeypatch.setenv("XADB_HOST", "127.0.0.1")
    monkeypatch.setenv("XADB_PORT", "8123")
    monkeypatch.delenv("XADB_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("XADB_ALLOWED_ORIGINS", raising=False)

    settings = Settings(_env_file=None)

    assert settings.env == "prod"
    assert settings.port == 8123
    assert settings.origin_allowlist == ("http://127.0.0.1:8123",)


def test_invalid_host_and_origin_allowlists_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, allowed_hosts="127.0.0.1:9999")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, allowed_origins="http://evil.example:5173")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, allowed_origins="*")


def test_import_roots_environment_parses_multiple_windows_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "XADB_IMPORT_ROOTS",
        r"research=C:\Data Warehouse\CSV;archive=D:\Parquet\2026",
    )

    settings = Settings(_env_file=None)

    assert settings.import_roots == {
        "research": r"C:\Data Warehouse\CSV",
        "archive": r"D:\Parquet\2026",
    }


@pytest.mark.parametrize(
    "value",
    [
        "research",
        "research=",
        r"=C:\Data",
        r"bad/id=C:\Data",
        r"research=C:\Data;;archive=D:\Data",
        r"research=C:\Data;research=D:\Data",
    ],
)
def test_malformed_import_roots_environment_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("XADB_IMPORT_ROOTS", value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_empty_import_roots_environment_disables_import_by_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XADB_IMPORT_ROOTS", "")
    settings = Settings(_env_file=None)
    assert settings.import_roots == {}
