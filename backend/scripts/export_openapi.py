from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

OPENAPI_PATH = BACKEND_ROOT / "openapi" / "openapi.json"


def openapi_schema() -> dict[str, Any]:
    settings = Settings(
        _env_file=None,
        env="dev",
        host="127.0.0.1",
        port=8000,
        api_version="1.0",
        import_roots={},
    )
    return create_app(settings).openapi()


def serialize_openapi_schema(schema: dict[str, Any]) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2) + "\n"


def export_openapi(destination: Path | None = None) -> Path:
    output_path = destination or OPENAPI_PATH
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        serialize_openapi_schema(openapi_schema()), encoding="utf-8", newline="\n"
    )
    return output_path


def main() -> None:
    export_openapi()
    print("Exported backend/openapi/openapi.json")


if __name__ == "__main__":
    main()
