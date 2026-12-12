"""Everything that happens between 'Submit' and a saved, analysed report. No Streamlit imports."""
from datetime import timedelta

import config
from ai_model.classifier import predict
from database.create_database import (
    email_log_for_report,
    fetch_reports,
    get_report,
    insert_report,
)
from utils import image_utils
from utils.alert_utils import dispatch_notifications, get_active_alerts
from utils.exif_utils import extract_taken_at
from utils.hotspot_utils import hotspot_for_report, refresh_hotspots_and_scores
from utils.location_utils import (
    distance_from_pilot_km,
    fmt_coords,
    outside_pilot_area,
    valid_coordinates,
)
from utils.time_utils import fmt_local, now_utc, parse_ts, to_iso
from utils.verification import decide_status
from utils.weather_utils import get_rainfall, manual_rainfall

AUTO_RAIN = "Auto (live from Open-Meteo)"


class ReportError(ValueError):
    """A problem the user can fix; the message is safe to show."""


def submit_report(photo_bytes, latitude, longitude, severity, description="", landmark="",
                  rainfall_choice=AUTO_RAIN, now=None, is_demo=False, rainfall_override_mm=None,
                  request_correction=False, correction_note=""):
    now = now or now_utc()
    if not photo_bytes:
        raise ReportError("Please upload a photo of the flooding — it is required.")
    if latitude is None or longitude is None or not valid_coordinates(latitude, longitude):
        raise ReportError("Please set a valid location (latitude/longitude). Tap the map or enter coordinates.")
    if severity not in config.SEVERITY_SCORE:
        raise ReportError("Please choose a severity: Low, Medium or High.")
    description = (description or "").strip()[: config.MAX_DESCRIPTION_CHARS]
    landmark = (landmark or "").strip()[: config.MAX_LANDMARK_CHARS]
    correction_note = (correction_note or "").strip()[: config.MAX_DESCRIPTION_CHARS]
    latitude, longitude = float(latitude), float(longitude)
    if rainfall_override_mm is not None:
        try:
            rainfall_override_mm = float(rainfall_override_mm)
        except (TypeError, ValueError):
            raise ReportError("Manual rainfall must be a number in mm/hr.")
        if not 0 <= rainfall_override_mm <= 300:
            raise ReportError("Manual rainfall must be between 0 and 300 mm/hr.")

    try:
        rel_path, photo_hash, saved = image_utils.save_upload(photo_bytes)
    except image_utils.ImageError as exc:
        raise ReportError(str(exc))

    flags = []
    # 1) location far outside the pilot area
    if outside_pilot_area(latitude, longitude):
        flags.append(f"Location is {distance_from_pilot_km(latitude, longitude):.0f} km from the pilot area ({config.PILOT_NAME}).")
    # 2) old photo being re-used (EXIF capture time)
    taken = extract_taken_at(photo_bytes)
    if taken and (now - taken) > timedelta(hours=config.STALE_PHOTO_HOURS):
        flags.append(f"Photo was taken {(now - taken).total_seconds() / 3600:.0f} h ago, not just now.")
    # 3) same picture submitted before
    since = to_iso(now - timedelta(hours=config.DUPLICATE_PHOTO_LOOKBACK_H))
    for old in fetch_reports(since_iso=since):
        if old.get("photo_hash") and image_utils.hamming(old["photo_hash"], photo_hash) <= config.DUPLICATE_PHOTO_HAMMING:
            flags.append(f"This photo looks identical to report #{old['report_id']}.")
            break

    pred = predict(saved)
    status, reasons = decide_status(pred.label, pred.confidence, flags)
    if pred.message:
        reasons.append(pred.message)

    # rainfall: live, or the user's manual choice, or unavailable
    if rainfall_override_mm is not None:
        rain_mm, rain_src = rainfall_override_mm, "manual"
    elif rainfall_choice and rainfall_choice != AUTO_RAIN:
        rain_mm, rain_src = manual_rainfall(rainfall_choice), "manual"
    else:
        w = get_rainfall(latitude, longitude)
        rain_mm, rain_src = w["rainfall_mm"], w["source"]

    report_data = {
        "photo_path": rel_path, "photo_hash": photo_hash, "latitude": latitude, "longitude": longitude,
        "severity": severity, "description": description, "landmark": landmark, "timestamp": to_iso(now),
        "ai_prediction": pred.label, "ai_confidence": round(pred.confidence, 4), "ai_backend": pred.backend,
        "report_status": status, "review_note": " ".join(reasons), "rainfall_mm": rain_mm,
        "rainfall_source": rain_src, "is_demo": int(is_demo),
    }
    correction_request = None
    if request_correction:
        location = landmark or fmt_coords(latitude, longitude)
        correction_request = {
            "recipient": config.CORRECTION_DEPARTMENT_EMAIL,
            "subject": "AquaSight correction review request",
            "body": (
                "A citizen requested a correction review for this flood report.\n\n"
                f"Location: {location}\n"
                f"Coordinates: {fmt_coords(latitude, longitude)}\n"
                f"Submitted: {fmt_local(to_iso(now), '%d %b %Y, %H:%M %Z')}\n"
                f"Severity: {severity}\n"
                f"Description: {description or 'No description provided.'}\n\n"
                f"Correction request: {correction_note or 'Please review the attached report and correct the relevant record if appropriate.'}\n\n"
                "The attached PDF contains the submitted photograph and full report details."
            ),
            "request_note": correction_note,
            "created_at": to_iso(now),
        }
    report_id = insert_report(report_data, correction_request=correction_request)
    email_record = next(
        (
            entry for entry in email_log_for_report(report_id)
            if entry["request_type"] == "correction"
        ),
        None,
    )
    hotspots = refresh_hotspots_and_scores(now=now)
    alerts = get_active_alerts(hotspots)
    notices = dispatch_notifications(alerts)
    return {
        "report": get_report(report_id),
        "prediction": pred,
        "status": status,
        "reasons": reasons,
        "hotspot": hotspot_for_report(hotspots, report_id),
        "alerts": alerts,
        "notifications": notices,
        "email_request": (
            {"email_id": email_record["email_id"], "status": email_record["request_status"]}
            if email_record else None
        ),
    }
