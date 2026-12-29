import time
from datetime import datetime, timezone, tzinfo


def utcnow() -> datetime:
    return datetime.now(timezone.utc)

def _local_tz() -> tzinfo:
    tz = datetime.now().astimezone().tzinfo
    return tz if tz is not None else timezone.utc

def to_millis(dt: datetime | None, tz: tzinfo | None = None) -> int:
    if dt is None:
        return time.time_ns() // 1_000_000

    target_tz = tz if tz is not None else _local_tz()

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=target_tz)
    else:
        dt = dt.astimezone(target_tz)

    delta = dt - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (delta.days * 86_400 + delta.seconds) * 1000 + delta.microseconds // 1000


def now_mills() -> int:
    return time.time_ns() // 1_000_000
