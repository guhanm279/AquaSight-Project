"""Duplicate/hotspot grouping and the hazard score (design doc sections 9-10)."""
from datetime import timedelta

import config
from database.create_database import apply_analysis, fetch_reports
from utils.location_utils import centroid, haversine_distance_m
from utils.time_utils import now_utc, parse_ts
from utils.weather_utils import rain_category

SEVERITY_SCORE = config.SEVERITY_SCORE


def report_density_score(count):
    return 2 if count <= 1 else (5 if count == 2 else 8)


def rainfall_score(rainfall_mm):
    if rainfall_mm is None:
        return 2  # conservative baseline when no rainfall value exists
    if rainfall_mm < 2.5:
        return 2
    return 5 if rainfall_mm <= 7.5 else 8


def calculate_hazard_score(severity, report_count, rainfall_mm):
    """0.4 x severity + 0.3 x report density + 0.3 x rainfall   (all three on a 2/5/8 scale)."""
    s = SEVERITY_SCORE.get(severity, 2)
    return round(0.4 * s + 0.3 * report_density_score(report_count) + 0.3 * rainfall_score(rainfall_mm), 1)


def risk_level(score, high_in_window=0):
    if score >= config.ALERT_SCORE or high_in_window >= config.ALERT_HIGH_REPORTS:
        return "High"
    return "Moderate" if score >= config.MODERATE_SCORE else "Low"


def _max_high_in_window(members, window_min):
    times = sorted(t for t, sev in members if sev == "High")
    best, lo = 0, 0
    for hi in range(len(times)):
        while (times[hi] - times[lo]).total_seconds() / 60 > window_min:
            lo += 1
        best = max(best, hi - lo + 1)
    return best


def compute_hotspots(reports=None, now=None, radius_m=None, window_min=None):
    """Group Verified reports (<= radius and <= window apart, chained) into hotspots.

    * hotspot_id = smallest report_id in the group, so IDs stay stable when more reports join.
    * Reports marked Duplicate attach to their target's hotspot but do NOT inflate its score.
    """
    radius_m = radius_m or config.HOTSPOT_RADIUS_M
    window_min = window_min or config.HOTSPOT_WINDOW_MIN
    now = now or now_utc()
    if reports is None:
        reports = fetch_reports(statuses=("Verified", "Duplicate"))
    verified = []
    for r in reports:
        t = parse_ts(r.get("timestamp"))
        if r.get("report_status") == "Verified" and t is not None:
            verified.append((t, r))
    verified.sort(key=lambda x: x[0])
    n = len(verified)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    deg_limit = radius_m / 111_000.0 * 1.2
    for i in range(n):
        ti, ri = verified[i]
        for j in range(i + 1, n):
            tj, rj = verified[j]
            if (tj - ti).total_seconds() / 60 > window_min:
                break  # sorted by time, so nothing further can match
            if abs(ri["latitude"] - rj["latitude"]) > deg_limit:
                continue
            if haversine_distance_m(ri["latitude"], ri["longitude"], rj["latitude"], rj["longitude"]) <= radius_m:
                a, b = find(i), find(j)
                if a != b:
                    parent[b] = a

    groups = {}
    for idx in range(n):
        groups.setdefault(find(idx), []).append(idx)

    by_report = {}
    hotspots = []
    for idxs in groups.values():
        members = [verified[i][1] for i in idxs]
        times = [verified[i][0] for i in idxs]
        hid = min(m["report_id"] for m in members)
        lat, lon = centroid([(m["latitude"], m["longitude"]) for m in members])
        spread = max(haversine_distance_m(lat, lon, m["latitude"], m["longitude"]) for m in members)
        rains = [m["rainfall_mm"] for m in members if m.get("rainfall_mm") is not None]
        rain = max(rains) if rains else None
        highest = max(members, key=lambda m: SEVERITY_SCORE.get(m["severity"], 2))["severity"]
        high_win = _max_high_in_window([(t, m["severity"]) for t, m in zip(times, members)], window_min)
        score = calculate_hazard_score(highest, len(members), rain)
        level = risk_level(score, high_win)
        if score >= config.ALERT_SCORE:
            trigger = f"Hazard score {score:.1f} is at or above {config.ALERT_SCORE:g}"
        elif high_win >= config.ALERT_HIGH_REPORTS:
            trigger = f"{high_win} High-severity reports within {window_min} minutes"
        elif level == "Moderate":
            trigger = f"Hazard score {score:.1f} is in the moderate band ({config.MODERATE_SCORE:g}–{config.ALERT_SCORE - 0.1:.1f})"
        else:
            trigger = "Below alert thresholds"
        last = max(times)
        landmark = next((m.get("landmark") for m in sorted(members, key=lambda m: -m["report_id"]) if m.get("landmark")), None)
        confs = [m["ai_confidence"] for m in members if m.get("ai_confidence") is not None]
        hs = {
            "hotspot_id": hid,
            "label": f"H-{hid:03d}",
            "reports": sorted(members, key=lambda m: -m["report_id"]),
            "report_ids": sorted(m["report_id"] for m in members),
            "report_count": len(members),
            "duplicate_count": 0,
            "highest_severity": highest,
            "high_in_window": high_win,
            "avg_confidence": sum(confs) / len(confs) if confs else None,
            "rainfall_mm": rain,
            "rainfall_known": rain is not None,
            "rain_label": rain_category(rain),
            "density_score": report_density_score(len(members)),
            "severity_score": SEVERITY_SCORE.get(highest, 2),
            "rain_score": rainfall_score(rain),
            "hazard_score": score,
            "level": level,
            "trigger": trigger,
            "latitude": lat,
            "longitude": lon,
            "radius_m": max(60.0, spread + 35.0),
            "first_time": min(times),
            "last_time": last,
            "last_timestamp": max(members, key=lambda m: parse_ts(m["timestamp"]))["timestamp"],
            "landmark": landmark,
            "active": (now - last) <= timedelta(hours=config.ACTIVE_WINDOW_HOURS),
        }
        hotspots.append(hs)
        for m in members:
            by_report[m["report_id"]] = hs
    for r in reports:
        if r.get("report_status") == "Duplicate" and r.get("duplicate_of") in by_report:
            hs = by_report[r["duplicate_of"]]
            hs["duplicate_count"] += 1
            by_report[r["report_id"]] = hs
    hotspots.sort(key=lambda h: h["hotspot_id"])
    return hotspots


def hotspot_for_report(hotspots, report_id):
    return next((h for h in hotspots if report_id in h["report_ids"]), None)


def refresh_hotspots_and_scores(now=None):
    """Recompute hotspots, persist hotspot_id / hazard_score per report, flag alert_sent. Returns hotspots."""
    reports = fetch_reports(statuses=("Verified", "Duplicate"))
    hotspots = compute_hotspots(reports, now=now)
    by_id = {h["hotspot_id"]: h for h in hotspots}
    by_member = {rid: h for h in hotspots for rid in h["report_ids"]}
    rows = []
    for r in reports:
        h = by_member.get(r["report_id"])
        if h is None and r["report_status"] == "Duplicate" and r.get("duplicate_of") in by_member:
            h = by_member[r["duplicate_of"]]
        if h is not None:
            alerting = 1 if (h["active"] and h["level"] in ("High", "Moderate")) else 0
            rows.append((r["report_id"], h["hotspot_id"], h["hazard_score"], alerting))
    apply_analysis(rows)
    return hotspots
