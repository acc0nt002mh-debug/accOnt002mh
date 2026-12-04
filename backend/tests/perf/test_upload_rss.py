from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from tests.fixtures.generate import write_generated_file

BACKEND_ROOT = Path(__file__).resolve().parents[2]
_MEASURE_SCRIPT = r"""
import ctypes
import io
import json
import os
import sys
import tempfile
from pathlib import Path

from app.config import Settings
from app.core.actors import Actor
from app.main import create_app
from app.projects.models import ProjectCreate
from fastapi.testclient import TestClient

mode, source_name = sys.argv[1:]
source_path = Path(source_name)
temporary = tempfile.TemporaryDirectory()
try:
    settings = Settings(
        _env_file=None,
        workspace_dir=Path(temporary.name) / "workspace",
        max_upload_bytes=128_000_000,
    )
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="RSS measurement"), Actor())
        if mode == "buffered-baseline":
            payload = source_path.read_bytes()
            source = io.BytesIO(payload)
        else:
            source = source_path.open("rb")
        try:
            app.state.source_service.receive_upload(project.id, source, "rss.csv")
        finally:
            source.close()
finally:
    temporary.cleanup()

if os.name == "nt":
    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(Counters),
        ctypes.c_ulong,
    ]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    process = kernel32.GetCurrentProcess()
    ok = psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb)
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    peak_bytes = int(counters.PeakWorkingSetSize)
else:
    import resource
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_bytes = int(value if sys.platform == "darwin" else value * 1024)
print(json.dumps({"peak_rss_bytes": peak_bytes}))
"""


def _measure_upload_peak(mode: str, source: Path) -> int:
    completed = subprocess.run(
        [sys.executable, "-c", _MEASURE_SCRIPT, mode, str(source)],
        cwd=BACKEND_ROOT,
        capture_output=True,
        check=False,
        text=True,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "The isolated RSS measurement process failed: " + completed.stderr[-2000:]
        )
    result = json.loads(completed.stdout.splitlines()[-1])
    return int(result["peak_rss_bytes"])


def test_streamed_upload_rss_is_below_first_measured_buffered_baseline(
    tmp_path: Path, record_property: Any
) -> None:
    source = tmp_path / "generated.csv"
    write_generated_file(source, 64 * 1024 * 1024 + 7)

    buffered_baseline = _measure_upload_peak("buffered-baseline", source)
    streamed_peak = _measure_upload_peak("streamed", source)

    record_property("upload_rss_first_measured_buffered_baseline_bytes", buffered_baseline)
    record_property("upload_rss_streamed_peak_bytes", streamed_peak)
    assert streamed_peak < buffered_baseline, (
        "The streamed source upload exceeded the first measured full-buffer RSS baseline: "
        f"streamed={streamed_peak:,} bytes, baseline={buffered_baseline:,} bytes"
    )
