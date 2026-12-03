from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.clock import SystemClock, utc_timestamp


def test_system_clock_returns_utc_aware_datetime() -> None:
    value = SystemClock().now()

    assert value.tzinfo is not None
    assert value.utcoffset() == timedelta(0)


def test_utc_timestamp_normalizes_offsets_and_uses_z_suffix() -> None:
    value = datetime(2026, 12, 3, 3, 0, 0, 123456, tzinfo=timezone(timedelta(hours=3)))

    assert utc_timestamp(value) == "2026-12-03T00:00:00.123456Z"


def test_utc_timestamp_rejects_naive_datetimes() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        utc_timestamp(datetime(2026, 12, 3))
