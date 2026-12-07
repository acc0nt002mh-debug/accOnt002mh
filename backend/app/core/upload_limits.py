from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import problem_response
from app.core.ids import new_ulid

MAX_MULTIPART_OVERHEAD_BYTES = 64 * 1024


class UploadRequestBodyLimit:
    """Bound upload-route request bodies before downstream parsing or spooling."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_file_bytes: int,
        max_overhead_bytes: int = MAX_MULTIPART_OVERHEAD_BYTES,
    ) -> None:
        if max_file_bytes <= 0 or max_overhead_bytes <= 0:
            raise ValueError("Upload body limits must be positive.")
        self.app = app
        self.max_body_bytes = max_file_bytes + max_overhead_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._is_source_upload_path(scope) and self._content_type_count(scope) > 1:
            await self._send_problem(
                scope,
                receive,
                send,
                status_code=400,
                code="DUPLICATE_CONTENT_TYPE",
                title="Malformed request headers",
                detail="A request must contain exactly one Content-Type header.",
            )
            return

        if not self._is_source_upload_path(scope):
            await self.app(scope, receive, send)
            return

        received_bytes = 0
        exceeded = False

        async def limited_receive() -> Message:
            nonlocal received_bytes, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_body_bytes:
                    exceeded = True
                    # Starlette closes partial spooled files when parsing or its
                    # receive stream raises. Suppress downstream output and return
                    # the structured 413 from this middleware.
                    raise _RequestBodyLimitExceeded("Multipart body exceeds its limit.")
            return message

        async def limited_send(message: Message) -> None:
            if not exceeded:
                await send(message)

        try:
            await self.app(scope, limited_receive, limited_send)
        except _RequestBodyLimitExceeded:
            # Only the body cap itself becomes a structured 413. Other parser,
            # endpoint, cleanup, disconnect, and cancellation failures must
            # retain their original behavior.
            pass

        if exceeded:
            await self._send_problem(
                scope,
                receive,
                send,
                status_code=413,
                code="PAYLOAD_TOO_LARGE",
                title="Payload too large",
                detail="The upload request exceeds the configured request-body limit.",
            )

    @staticmethod
    def _content_type_count(scope: Scope) -> int:
        return sum(
            1 for name, _value in scope.get("headers", []) if name.lower() == b"content-type"
        )

    @staticmethod
    async def _send_problem(
        scope: Scope,
        receive: Receive,
        send: Send,
        *,
        status_code: int,
        code: str,
        title: str,
        detail: str,
    ) -> None:
        state = scope.setdefault("state", {})
        request_id = state.get("request_id")
        if not isinstance(request_id, str):
            request_id = new_ulid()
            state["request_id"] = request_id
        response = problem_response(
            request_id=request_id,
            path=str(scope.get("path", "/")),
            status_code=status_code,
            code=code,
            title=title,
            detail=detail,
        )
        await response(scope, receive, send)

    @staticmethod
    def _is_source_upload_path(scope: Scope) -> bool:
        if scope.get("type") != "http" or scope.get("method", "").upper() != "POST":
            return False
        path = str(scope.get("path", ""))
        root_path = str(scope.get("root_path", "")).rstrip("/")
        if root_path and (path == root_path or path.startswith(f"{root_path}/")):
            path = path[len(root_path) :] or "/"
        return (
            path.startswith("/api/v1/projects/")
            and path.endswith("/sources")
            and path.count("/") == 5
        )


class _RequestBodyLimitExceeded(Exception):
    pass
