from __future__ import annotations

from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings
from app.core.errors import HARDENING_HEADERS, problem_response
from app.core.ids import new_ulid

_ALLOWED_FETCH_SITES = frozenset({"same-origin", "none"})


def _header_values(scope: Scope, name: str) -> list[str]:
    encoded_name = name.lower().encode("ascii")
    return [
        value.decode("latin-1")
        for header_name, value in scope.get("headers", [])
        if header_name.lower() == encoded_name
    ]


class LocalRequestGuard:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.allowed_hosts = frozenset(host.casefold() for host in settings.host_allowlist)
        self.allowed_origins = frozenset(origin.casefold() for origin in settings.origin_allowlist)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = new_ulid()
        state = scope.setdefault("state", {})
        state["request_id"] = request_id

        async def hardened_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                protected_names = {
                    name.casefold().encode("ascii") for name in (*HARDENING_HEADERS, "X-Request-ID")
                }
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in protected_names
                ]
                headers.extend(
                    (name.casefold().encode("ascii"), value.encode("latin-1"))
                    for name, value in {
                        **HARDENING_HEADERS,
                        "X-Request-ID": request_id,
                    }.items()
                )
                message = {**message, "headers": headers}
            await send(message)

        host_values = _header_values(scope, "host")
        if len(host_values) != 1 or host_values[0].casefold() not in self.allowed_hosts:
            await self._reject(
                scope,
                receive,
                hardened_send,
                request_id,
                421,
                "HOST_NOT_ALLOWED",
                "Misdirected request",
                "The request host is not allowed.",
            )
            return

        method = str(scope["method"]).upper()
        origins = _header_values(scope, "origin")
        fetch_sites = [value.casefold() for value in _header_values(scope, "sec-fetch-site")]

        origin_invalid = len(origins) > 1
        if method != "GET":
            origin_invalid = origin_invalid or len(origins) != 1
            if len(origins) == 1:
                origin_invalid = origin_invalid or origins[0].casefold() not in self.allowed_origins
            if fetch_sites and (
                len(fetch_sites) != 1 or fetch_sites[0] not in _ALLOWED_FETCH_SITES
            ):
                origin_invalid = True
        else:
            if origins:
                origin_invalid = origin_invalid or origins[0].casefold() not in self.allowed_origins
            if "cross-site" in fetch_sites:
                origin_invalid = True

        if origin_invalid:
            await self._reject(
                scope,
                receive,
                hardened_send,
                request_id,
                403,
                "ORIGIN_NOT_ALLOWED",
                "Origin not allowed",
                "The request origin or fetch metadata is not allowed.",
            )
            return

        if method != "GET":
            client_headers = _header_values(scope, "x-xadb-client")
            if client_headers != ["web"]:
                await self._reject(
                    scope,
                    receive,
                    hardened_send,
                    request_id,
                    403,
                    "CSRF_HEADER_MISSING",
                    "Client header required",
                    "State-changing requests must include X-XADB-Client: web.",
                )
                return

        await self.app(scope, receive, hardened_send)

    async def _reject(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        request_id: str,
        status_code: int,
        code: str,
        title: str,
        detail: str,
    ) -> None:
        response: Response = problem_response(
            request_id=request_id,
            path=str(scope.get("path", "/")),
            status_code=status_code,
            code=code,
            title=title,
            detail=detail,
        )
        await response(scope, receive, send)
