from __future__ import annotations

import ipaddress
import logging
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI

from app.api.v1.problem_handlers import register_problem_handlers
from app.api.v1.router import router as api_v1_router
from app.audit.service import AuditService
from app.config import Settings
from app.core.clock import SystemClock
from app.core.logging import configure_logging
from app.core.security import LocalRequestGuard
from app.core.upload_limits import UploadRequestBodyLimit
from app.idempotency.store import IdempotencyStore
from app.ingestion.service import SourceService
from app.projects.service import ProjectService
from app.storage.migrate import Migrator
from app.storage.sqlite import Database
from app.storage.workspace import Workspace

API_CONTRACT_VERSION = "0.3.0"


def create_app(settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        workspace = Workspace(settings.workspace_dir)
        workspace.ensure_layout()
        database = Database(workspace.database_path)
        migrator = Migrator(database)
        migrator.apply_all()
        clock = SystemClock()
        audit_service = AuditService(clock=clock)
        idempotency_store = IdempotencyStore(clock=clock)
        source_service = SourceService(
            database,
            workspace,
            audit_service,
            settings,
            clock=clock,
            idempotency_store=idempotency_store,
        )
        source_service.recover_interrupted()
        app.state.workspace = workspace
        app.state.database = database
        app.state.migrator = migrator
        app.state.audit_service = audit_service
        app.state.source_service = source_service
        app.state.project_service = ProjectService(
            database,
            audit_service,
            clock=clock,
            counts_provider=source_service,
            active_work_provider=source_service,
            stage_providers=(source_service,),
        )
        app.state.idempotency_store = idempotency_store
        yield

    app = FastAPI(
        title="X-AgenticDB API",
        version=API_CONTRACT_VERSION,
        docs_url="/docs" if settings.env == "dev" else None,
        redoc_url="/redoc" if settings.env == "dev" else None,
        openapi_url="/openapi.json" if settings.env == "dev" else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    register_problem_handlers(app)
    app.add_middleware(
        UploadRequestBodyLimit,
        max_file_bytes=settings.max_upload_bytes,
    )
    app.add_middleware(LocalRequestGuard, settings=settings)
    app.include_router(api_v1_router, prefix="/api/v1")

    original_openapi = app.openapi

    def openapi_with_problem_media_types() -> dict[str, Any]:
        schema = original_openapi()
        for path_item in schema.get("paths", {}).values():
            for operation in path_item.values():
                if not isinstance(operation, dict):
                    continue
                responses = operation.get("responses", {})
                if not isinstance(responses, dict):
                    continue
                for response in responses.values():
                    if not isinstance(response, dict):
                        continue
                    content = response.get("content")
                    if isinstance(content, dict) and "application/problem+json" in content:
                        # FastAPI adds a default JSON type too; runtime errors use Problem+JSON.
                        content.pop("application/json", None)

        client_header_parameter = {
            "name": "X-XADB-Client",
            "in": "header",
            "required": True,
            "description": "Required for state-changing requests; the accepted value is web.",
            "schema": {"type": "string", "enum": ["web"]},
        }
        paths = schema.get("paths", {})
        write_methods = {"post", "put", "patch", "delete", "options", "head", "trace"}
        for path_item in paths.values():
            if not isinstance(path_item, dict):
                continue
            for method, operation in path_item.items():
                if method.lower() not in write_methods or not isinstance(operation, dict):
                    continue
                parameters = operation.setdefault("parameters", [])
                if not any(
                    parameter.get("name") == "X-XADB-Client" and parameter.get("in") == "header"
                    for parameter in parameters
                    if isinstance(parameter, dict)
                ):
                    parameters.append(dict(client_header_parameter))
        return schema

    app.openapi = openapi_with_problem_media_types  # type: ignore[method-assign]
    return app


def bind_loopback_socket(settings: Settings) -> socket.socket:
    address = ipaddress.ip_address(settings.host)
    if not address.is_loopback:
        raise ValueError("The backend may bind only to a loopback address.")

    family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
    server_socket = socket.socket(family, socket.SOCK_STREAM)
    try:
        server_socket.bind((settings.host, settings.port))
        bound_address = server_socket.getsockname()
        bound_ip = ipaddress.ip_address(bound_address[0])
        if not bound_ip.is_loopback or bound_address[1] != settings.port:
            raise RuntimeError("The bound socket failed the loopback and fixed-port self-check.")
        server_socket.listen(2048)
        return server_socket
    except OSError as exc:
        server_socket.close()
        raise RuntimeError(
            f"Could not bind {settings.host}:{settings.port}; the configured port is fixed "
            "and no fallback port will be selected."
        ) from exc
    except Exception:
        server_socket.close()
        raise


def run_server(settings: Settings | None = None) -> None:
    active_settings = settings or Settings()
    configure_logging()
    server_socket = bind_loopback_socket(active_settings)
    bound_address = server_socket.getsockname()
    display_host = f"[{bound_address[0]}]" if ":" in bound_address[0] else bound_address[0]
    logging.getLogger("xagenticdb").info(
        "Backend bound to loopback address %s:%s",
        display_host,
        bound_address[1],
    )
    if active_settings.env == "dev":
        open_url = "http://localhost:5173/"
    else:
        display_host = (
            f"[{active_settings.host}]" if ":" in active_settings.host else active_settings.host
        )
        open_url = f"http://{display_host}:{active_settings.port}/"
    logging.getLogger("xagenticdb").info("Open X-AgenticDB at %s", open_url)

    server = uvicorn.Server(
        uvicorn.Config(
            create_app(active_settings),
            log_config=None,
            access_log=False,
        )
    )
    try:
        server.run(sockets=[server_socket])
    finally:
        server_socket.close()


def main() -> None:
    try:
        run_server()
    except RuntimeError as exc:
        logging.getLogger("xagenticdb").error("%s", exc)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
