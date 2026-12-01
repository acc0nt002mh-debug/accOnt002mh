import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from app.main import bind_loopback_socket


def _available_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        return int(reservation.getsockname()[1])


def test_startup_socket_binds_only_to_loopback_and_fixed_port(settings_factory) -> None:
    port = _available_port()
    settings = settings_factory(port=port)

    server_socket = bind_loopback_socket(settings)
    try:
        bound_host, bound_port = server_socket.getsockname()[:2]
        assert bound_host == "127.0.0.1"
        assert bound_port == port
    finally:
        server_socket.close()


def test_busy_configured_port_fails_without_fallback(settings_factory) -> None:
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    port = int(blocker.getsockname()[1])
    settings = settings_factory(port=port)

    try:
        with pytest.raises(RuntimeError, match="no fallback port"):
            bind_loopback_socket(settings)
    finally:
        blocker.close()


def test_launcher_fails_clearly_when_configured_port_is_busy() -> None:
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    port = int(blocker.getsockname()[1])
    environment = os.environ.copy()
    environment.update(
        {
            "XADB_ENV": "dev",
            "XADB_HOST": "127.0.0.1",
            "XADB_PORT": str(port),
        }
    )
    environment.pop("XADB_ALLOWED_HOSTS", None)
    environment.pop("XADB_ALLOWED_ORIGINS", None)

    try:
        completed = subprocess.run(
            [sys.executable, "-m", "app.main"],
            cwd=Path(__file__).resolve().parents[2],
            env=environment,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    finally:
        blocker.close()

    assert completed.returncode == 1
    assert "no fallback port will be selected" in completed.stderr
