"""Load / clear a realistic demo scenario so the website can be shown before real reports exist."""
import random
from datetime import timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import config
from database.create_database import delete_demo_reports, insert_report
from utils import image_utils
from utils.hotspot_utils import refresh_hotspots_and_scores
from utils.time_utils import now_utc, to_iso

M_PER_DEG_LAT = 111_320.0


def _demo_photo(seed, flooded=True):
    """Illustrative placeholder picture (clearly labelled DEMO) — not a real photo."""
    rnd = random.Random(seed)
    w, h = 640, 400
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        if t < 0.38:
            c = (int(150 + 60 * t), int(190 + 40 * t), int(225 - 20 * t))
        elif flooded:
            c = (int(95 + 40 * t), int(115 + 35 * t), int(120 + 10 * t))
        else:
            c = (int(80 + 30 * t),) * 3
        d.line([(0, y), (w, y)], fill=c)
    for i in range(7):
        x = rnd.randint(0, w - 90)
        bh = rnd.randint(60, 120)
        d.rectangle([x, int(h * 0.38) - bh, x + rnd.randint(50, 90), int(h * 0.38)], fill=(70, 80, 95))
    if flooded:
        for _ in range(40):
            y = rnd.randint(int(h * 0.42), h - 5)
            x = rnd.randint(0, w - 80)
            d.line([(x, y), (x + rnd.randint(30, 90), y)], fill=(170, 190, 200), width=2)
    img = img.filter(ImageFilter.GaussianBlur(1.2))
    ImageDraw.Draw(img).text((12, h - 24), "DEMO IMAGE — placeholder, not a real photo", fill=(255, 255, 255))
    return img


def _save(img):
    import io
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    rel, h, _ = image_utils.save_upload(buf.getvalue())
    return rel, h


def load_demo_scenario(now=None):
    """Creates a High-risk cluster, a Moderate cluster, a Low report, a Needs-Review and a Rejected report."""
    now = now or now_utc()
    lat0, lon0 = config.DEFAULT_LAT, config.DEFAULT_LON

    def off(north_m, east_m):
        return lat0 + north_m / M_PER_DEG_LAT, lon0 + east_m / (M_PER_DEG_LAT * 0.974)

    plan = [  # (north_m, east_m, severity, minutes_ago, rain_mm, status, prediction, conf, landmark)
        (0, 0, "High", 38, 10.0, "Verified", "Flood", 0.93, "Near the main gate"),
        (22, 18, "High", 29, 10.0, "Verified", "Flood", 0.88, None),
        (-30, 25, "Medium", 21, 10.0, "Verified", "Flood", 0.81, None),
        (35, -20, "High", 12, 10.0, "Verified", "Flood", 0.90, None),
        (420, 310, "Medium", 25, 5.0, "Verified", "Flood", 0.84, "Library road junction"),
        (445, 335, "Medium", 14, 5.0, "Verified", "Flood", 0.76, None),
        (-520, -380, "Low", 17, 1.0, "Verified", "Flood", 0.79, "Hostel lane"),
        (230, -540, "Medium", 9, 5.0, "Needs Review", "Flood", 0.58, "Canteen back road"),
        (-210, 520, "Low", 6, 1.0, "Rejected", "Non-Flood", 0.91, "Sports ground"),
    ]
    created = 0
    for i, (n, e, sev, mins, rain, status, pred, conf, lm) in enumerate(plan):
        lat, lon = off(n, e)
        rel, ph = _save(_demo_photo(i, flooded=(pred == "Flood")))
        insert_report({
            "photo_path": rel, "photo_hash": ph, "latitude": lat, "longitude": lon, "severity": sev,
            "description": "[DEMO] sample report", "landmark": lm, "timestamp": to_iso(now - timedelta(minutes=mins)),
            "ai_prediction": pred, "ai_confidence": conf, "ai_backend": "demo-seed", "report_status": status,
            "review_note": "Demo data.", "rainfall_mm": rain, "rainfall_source": "manual", "is_demo": 1,
        })
        created += 1
    refresh_hotspots_and_scores(now=now)
    return created


def clear_demo_data():
    for p in delete_demo_reports():
        image_utils.remove_photo(p)
    refresh_hotspots_and_scores()
