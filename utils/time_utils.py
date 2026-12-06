from datetime import datetime, timedelta, timezone

import config

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


def local_tz():
    if ZoneInfo is not None:
        try:
            return ZoneInfo(config.APP_TIMEZONE)
        except Exception:
            pass
    return timezone(timedelta(hours=5, minutes=30))


def now_utc():
    return datetime.now(timezone.utc)


def to_iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_ts(value):
    """ISO string -> aware datetime (naive values are assumed UTC). None on failure."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def fmt_local(value, fmt="%d %b %Y, %H:%M"):
    dt = parse_ts(value)
    return dt.astimezone(local_tz()).strftime(fmt) if dt else "—"


def fmt_clock(value=None):
    """24-hour local time with zone, e.g. '14:22 IST'."""
    dt = parse_ts(value) if value is not None else now_utc()
    return dt.astimezone(local_tz()).strftime("%H:%M %Z") if dt else "—"


def time_ago(value, now=None):
    """Compact relative time: 'just now', '6m ago', '3h ago', '2d ago'."""
    dt = parse_ts(value)
    if not dt:
        return "—"
    secs = max(0, int(((now or now_utc()) - dt).total_seconds()))
    if secs < 60:
        return "just now"
    if secs < 3600:
        return f"{secs // 60}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"
