from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def utc_now() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(UTC)


def to_local_datetime(dt_utc: datetime, timezone: str = "America/Lima") -> datetime:
    """Convert a UTC (or naive-assumed-UTC) datetime to the configured local timezone."""
    aware_dt = dt_utc.replace(tzinfo=UTC) if dt_utc.tzinfo is None else dt_utc
    return aware_dt.astimezone(ZoneInfo(timezone))


def compute_business_date(
    dt_utc: datetime,
    timezone: str = "America/Lima",
    cutoff: time = time(2, 0),
) -> date:
    """Compute operational business_date in local timezone subtracting business_day_cutoff_time."""
    local_dt = to_local_datetime(dt_utc, timezone=timezone)
    shifted = local_dt - timedelta(
        hours=cutoff.hour,
        minutes=cutoff.minute,
        seconds=cutoff.second,
        microseconds=cutoff.microsecond,
    )
    return shifted.date()


def is_non_working_day(target_date: date, non_working_days: Sequence[int]) -> bool:
    """Check whether target_date ISO weekday (1=Mon..7=Sun) is configured as non-working."""
    return target_date.isoweekday() in set(non_working_days)
