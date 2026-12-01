from __future__ import annotations

from typing import cast

from fastapi import Request

from app.config import Settings


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)
