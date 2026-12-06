"""Website alerts (primary) and optional Telegram notifications."""
import requests

import config
from database.create_database import alert_already_sent, log_alert
from utils.hotspot_utils import compute_hotspots
from utils.time_utils import fmt_local, now_utc, to_iso
from utils.weather_utils import rain_text

LEVEL_RANK = {"High": 0, "Moderate": 1, "Low": 2}

ADVICE = {
    "High": ["Avoid this route if possible.", "Maintenance team may need to check drainage."],
    "Moderate": ["Use caution and expect slow traffic.", "Keep an eye on this location; conditions may worsen."],
    "Low": ["No action needed."],
}


def get_active_alerts(hotspots=None):
    """Active (recent) hotspots at Moderate or High level, worst first."""
    hs = compute_hotspots() if hotspots is None else hotspots
    alerts = [h for h in hs if h["active"] and h["level"] in ("High", "Moderate", "Low")]
    return sorted(alerts, key=lambda a: (LEVEL_RANK[a["level"]], -a["hazard_score"], -a["report_count"]))


def alert_title(alert):
    return alert.get("landmark") or f"Hotspot {alert.get('label', '')}".strip()


def telegram_configured():
    token, chat = config.telegram_credentials()
    return bool(token and chat)


def build_telegram_text(alert):
    return (
        "🚨 AquaSight High Flood Alert\n\n"
        f"Location: {alert_title(alert)}\n"
        f"Verified reports: {alert.get('report_count', 1)}\n"
        f"Severity: {alert.get('highest_severity', 'Unknown')}\n"
        f"Rainfall: {rain_text(alert.get('rainfall_mm'))}\n"
        f"Hazard Score: {alert.get('hazard_score', 0):.1f} / 10\n"
        f"Time: {fmt_local(alert.get('last_timestamp'))}\n\n"
        "Please inspect drainage and avoid unnecessary travel.\n"
        f"Map: https://www.openstreetmap.org/?mlat={alert['latitude']:.5f}&mlon={alert['longitude']:.5f}#map=18/{alert['latitude']:.5f}/{alert['longitude']:.5f}"
    )



def send_telegram_alert(alert, text=None):
    """Returns (ok, message). Never raises."""
    token, chat_id = config.telegram_credentials()

    if not token or not chat_id:
        return False, "Telegram credentials are not configured."

    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={
                "chat_id": chat_id,
                "text": text or build_telegram_text(alert)
            },
            timeout=10
        )
        r.raise_for_status()
        return True, "Telegram alert sent."

    except requests.HTTPError as exc:
        if exc.response is not None:
            return False, (
                f"Telegram HTTP {exc.response.status_code}: "
                f"{exc.response.text[:500]}"
            )
        return False, "Telegram HTTP error."

    except requests.RequestException as exc:
        return False, f"Telegram delivery failed ({type(exc).__name__})."



def dispatch_notifications(alerts):
    """Send High, Moderate and Low alerts to Telegram once per hotspot."""
    results = []

    if not telegram_configured():
        return results

    for a in alerts:
        level = a["level"]

        if level not in ("High", "Moderate", "Low"):
            continue

        if alert_already_sent(a["hotspot_id"], level, "telegram"):
            continue

        ok, msg = send_telegram_alert(a)

        log_alert(
            a["hotspot_id"],
            level,
            "telegram",
            ok,
            msg,
            to_iso(now_utc())
        )

        results.append(f'{a["label"]} ({level}): {msg}')

    return results

