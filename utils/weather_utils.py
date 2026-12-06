"""Open-Meteo rainfall (free, no API key) with an offline/manual fallback."""
import requests

import config

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"


def rain_category(mm):
    if mm is None:
        return "Unavailable"
    if mm < 0.1:
        return "No rain"
    if mm < 2.5:
        return "Light"
    if mm <= 7.5:
        return "Moderate"
    return "Heavy"


def rain_text(mm):
    return "Unavailable" if mm is None else f"{rain_category(mm)} ({mm:.1f} mm/hr)"


def parse_open_meteo(data):
    """Pick the *current* hour out of the 48-hour (yesterday + today) hourly series.

    The v1 code took the last three entries of the series, which are the *forecast*
    hours at the end of today, not recent rainfall.
    """
    cur = data.get("current") or {}
    current = cur.get("precipitation")
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    values = hourly.get("precipitation") or []
    last_1h = last_3h = None
    stamp = str(cur.get("time", ""))[:13]
    if stamp and times:
        key = stamp + ":00"
        if key in times:
            idx = times.index(key)
            window = [v for v in values[max(0, idx - 2): idx + 1] if v is not None]
            if idx < len(values) and values[idx] is not None:
                last_1h = float(values[idx])
            if window:
                last_3h = float(sum(window))
    candidates = [v for v in (last_1h, current) if v is not None]
    rainfall = float(max(candidates)) if candidates else None
    return {
        "rainfall_mm": rainfall,
        "current_precipitation_mm": None if current is None else float(current),
        "last_1h_mm": last_1h,
        "last_3h_mm": last_3h,
        "source": "open-meteo" if rainfall is not None else "unavailable",
    }


def get_rainfall(latitude, longitude, timeout=8):
    params = {
        "latitude": latitude, "longitude": longitude,
        "current": "precipitation", "hourly": "precipitation",
        "past_days": 1, "forecast_days": 1, "timezone": "auto",
    }
    try:
        r = requests.get(OPEN_METEO_URL, params=params, timeout=timeout)
        r.raise_for_status()
        return parse_open_meteo(r.json())
    except (requests.RequestException, ValueError, TypeError, KeyError):
        return {"rainfall_mm": None, "current_precipitation_mm": None, "last_1h_mm": None,
                "last_3h_mm": None, "source": "unavailable"}


def manual_rainfall(label):
    return config.RAIN_PRESETS.get(label)
