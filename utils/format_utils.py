"""Small display helpers shared by the UI and notifications."""
from utils.time_utils import local_tz, parse_ts


def rpt_id(report):
    """Human-friendly report code, e.g. RPT-2026-0842."""
    dt = parse_ts(report.get("timestamp"))
    year = dt.astimezone(local_tz()).year if dt else 0
    return f"RPT-{year}-{int(report['report_id']):04d}"


def score_text(score):
    return "—" if score is None else f"{score:.1f} / 10"
