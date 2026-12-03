from datetime import datetime, timezone

_override: datetime | None = None


def set_now(dt: datetime | None) -> None:
    global _override
    _override = dt


def now() -> datetime:
    if _override is not None:
        return _override
    return datetime.now(timezone.utc)
