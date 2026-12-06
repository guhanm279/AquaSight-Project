"""Pure helpers that turn report rows into numbers for the dashboard."""
from datetime import timedelta

from utils.time_utils import local_tz, now_utc, parse_ts


def hourly_counts(reports, now=None, hours=24):
    """Counts per local clock-hour for the last `hours` hours, oldest first: [(datetime, n), ...]."""
    tz = local_tz()
    end = (now or now_utc()).astimezone(tz).replace(minute=0, second=0, microsecond=0)
    buckets = [end - timedelta(hours=i) for i in range(hours - 1, -1, -1)]
    counts = {b: 0 for b in buckets}
    for r in reports:
        t = parse_ts(r.get("timestamp"))
        if t is None:
            continue
        key = t.astimezone(tz).replace(minute=0, second=0, microsecond=0)
        if key in counts:
            counts[key] += 1
    return [(b, counts[b]) for b in buckets]
