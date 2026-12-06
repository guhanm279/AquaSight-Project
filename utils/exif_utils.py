"""Read GPS position and capture time from a photo's EXIF block (phones usually include both)."""
import io
from datetime import datetime

from PIL import Image

import config
from utils.time_utils import local_tz


def _to_deg(value):
    d, m, s = (float(x) for x in value)
    return d + m / 60.0 + s / 3600.0


def _exif(image_bytes):
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            return img.getexif()
    except Exception:
        return None


def extract_gps(image_bytes):
    """Return (lat, lon) or None."""
    exif = _exif(image_bytes)
    if not exif:
        return None
    try:
        gps = exif.get_ifd(0x8825)
        if not gps or 2 not in gps or 4 not in gps:
            return None
        lat = _to_deg(gps[2])
        lon = _to_deg(gps[4])
        if str(gps.get(1, "N")).upper().startswith("S"):
            lat = -lat
        if str(gps.get(3, "E")).upper().startswith("W"):
            lon = -lon
        if lat == 0 and lon == 0:
            return None
        return round(lat, 6), round(lon, 6)
    except Exception:
        return None


def extract_taken_at(image_bytes):
    """Return an aware datetime for when the photo was taken (EXIF has no zone: assume pilot-area local time)."""
    exif = _exif(image_bytes)
    if not exif:
        return None
    raw = None
    try:
        raw = exif.get_ifd(0x8769).get(36867)  # DateTimeOriginal
    except Exception:
        pass
    raw = raw or exif.get(306)  # DateTime
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S").replace(tzinfo=local_tz())
    except ValueError:
        return None
