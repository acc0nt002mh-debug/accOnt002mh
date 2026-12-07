from __future__ import annotations

from collections.abc import Callable, Coroutine
from contextlib import aclosing
from typing import Any

from fastapi import HTTPException
from fastapi.routing import APIRoute
from python_multipart.multipart import parse_options_header
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import Request
from starlette.responses import Response


class _ClosingMultiPartParser(MultiPartParser):
    """Close parser-owned spools if Starlette omits an unfinished file from FormData."""

    async def parse(self) -> FormData:
        form = await super().parse()
        returned_file_ids = {
            id(value.file) for _, value in form.multi_items() if isinstance(value, UploadFile)
        }
        if any(id(file) not in returned_file_ids for file in self._files_to_close_on_error):
            # FastAPI closes files present in FormData after request handling. An unfinished
            # multipart part is absent from FormData, so close every parser-owned spool here.
            for file in self._files_to_close_on_error:
                file.close()
            raise MultiPartException("Invalid multipart data.")
        return form


class _ClosingMultipartRequest(Request):
    async def _get_form(
        self,
        *,
        max_files: int | float = 1000,
        max_fields: int | float = 1000,
        max_part_size: int = 1024 * 1024,
    ) -> FormData:
        if self._form is not None:
            return self._form

        content_type_header = self.headers.get("Content-Type")
        content_type, _ = parse_options_header(content_type_header)
        if content_type != b"multipart/form-data":
            return await super()._get_form(
                max_files=max_files,
                max_fields=max_fields,
                max_part_size=max_part_size,
            )

        try:
            async with aclosing(self.stream()) as stream:
                parser = _ClosingMultiPartParser(
                    self.headers,
                    stream,
                    max_files=max_files,
                    max_fields=max_fields,
                    max_part_size=max_part_size,
                )
                self._form = await parser.parse()
        except MultiPartException as exc:
            if "app" in self.scope:
                raise HTTPException(status_code=400, detail=exc.message) from exc
            raise
        assert self._form is not None
        return self._form


class SourceUploadRoute(APIRoute):
    """Use the cleanup-aware form parser only for the source upload operation."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()
        if (
            self.path != "/projects/{pid}/sources"
            or self.methods is None
            or "POST" not in self.methods
        ):
            return handler

        async def handle_upload(request: Request) -> Response:
            safe_request = _ClosingMultipartRequest(request.scope, request.receive)
            return await handler(safe_request)

        return handle_upload
