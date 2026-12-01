from __future__ import annotations

import logging


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def log_internal_exception(request_id: str, error: Exception) -> None:
    logging.getLogger("xagenticdb").error(
        "Unhandled API exception request_id=%s exception_type=%s",
        request_id,
        type(error).__name__,
    )
