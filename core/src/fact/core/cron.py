"""5-field cron expressions, always UTC: a scheduled task's `cron` and a project's benchmark `drift`."""

from datetime import UTC, datetime

from croniter import croniter

CRON_FIELDS = 5  # minute, hour, day of month, month, day of week


def cron_error(cron: str) -> str:
    """Why `cron` is not a 5-field cron expression; "" when it is one."""
    if len(cron.split()) != CRON_FIELDS:
        return f"cron {cron!r} must have {CRON_FIELDS} fields (minute hour day-of-month month day-of-week), in UTC"
    if not croniter.is_valid(cron):
        return f"cron {cron!r} is not a valid cron expression"
    return ""


def last_fire(cron: str, now: datetime) -> datetime:
    """Return the latest time `cron` fired before `now` (UTC)."""
    return croniter(cron, now.astimezone(UTC)).get_prev(datetime).astimezone(UTC)
