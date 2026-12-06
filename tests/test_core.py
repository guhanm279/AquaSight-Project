"""Run:  python -m unittest discover -s tests -v      (no Streamlit/TensorFlow needed)"""
import io
import json
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import config  # noqa: E402
from database import create_database as db  # noqa: E402
from utils import hotspot_utils as hu  # noqa: E402
from utils import alert_utils, exif_utils, image_utils, report_service, weather_utils  # noqa: E402
from utils.location_utils import haversine_distance_m  # noqa: E402
from utils.time_utils import now_utc, to_iso  # noqa: E402
from utils.verification import decide_status  # noqa: E402

M = 111_320.0  # metres per degree of latitude


def jpeg_bytes(color=(90, 110, 120), size=(320, 240), exif=None, noise_seed=None):
    arr = np.full((size[1], size[0], 3), color, np.uint8)
    if noise_seed is not None:
        arr = np.clip(arr + np.random.default_rng(noise_seed).integers(0, 90, arr.shape), 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "JPEG", exif=exif) if exif else Image.fromarray(arr).save(buf, "JPEG")
    return buf.getvalue()


class TempEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(db, "DB_PATH", t / "test.db"),
            mock.patch.object(config, "UPLOAD_DIR", t / "photos"),
            mock.patch.object(config, "LITE_MODEL_PATH", t / "lite.joblib"),
            mock.patch.object(config, "KERAS_MODEL_PATHS", [t / "none.h5"]),
            mock.patch.object(config, "MODEL_DIR", t),
            mock.patch.dict("os.environ", {"AQUASIGHT_BACKEND": "auto", "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}),
        ]
        for p in self.patches:
            p.start()
        db.initialize_database()
        self.now = now_utc()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def add(self, north_m=0, mins_ago=0, sev="High", rain=10.0, status="Verified", lm=None, **kw):
        return db.insert_report({
            "photo_path": "x.jpg", "latitude": config.DEFAULT_LAT + north_m / M, "longitude": config.DEFAULT_LON,
            "severity": sev, "timestamp": to_iso(self.now - timedelta(minutes=mins_ago)), "ai_prediction": "Flood",
            "ai_confidence": 0.9, "report_status": status, "rainfall_mm": rain, "landmark": lm, **kw})


class TestMaths(unittest.TestCase):
    def test_haversine(self):
        self.assertAlmostEqual(haversine_distance_m(13.0, 77.0, 14.0, 77.0), 111_195, delta=200)
        self.assertEqual(haversine_distance_m(13, 77, 13, 77), 0)

    def test_design_doc_example_scores(self):
        self.assertEqual(hu.calculate_hazard_score("High", 4, 10.0), 8.0)      # doc section 10
        self.assertEqual(hu.calculate_hazard_score("Medium", 2, 5.0), 5.0)
        self.assertEqual(hu.calculate_hazard_score("Low", 1, 0.0), 2.0)

    def test_rain_and_density_bands(self):
        self.assertEqual([hu.rainfall_score(x) for x in (0, 2.4, 2.5, 7.5, 7.6)], [2, 2, 5, 5, 8])
        self.assertEqual([hu.report_density_score(n) for n in (1, 2, 3, 9)], [2, 5, 8, 8])
        self.assertEqual(hu.rainfall_score(None), 2)

    def test_levels(self):
        self.assertEqual(hu.risk_level(3.9), "Low")
        self.assertEqual(hu.risk_level(4.0), "Moderate")
        self.assertEqual(hu.risk_level(6.9), "Moderate")
        self.assertEqual(hu.risk_level(7.0), "High")
        self.assertEqual(hu.risk_level(5.0, high_in_window=3), "High")


class TestVerification(unittest.TestCase):
    def test_decision_table(self):
        self.assertEqual(decide_status("Flood", 0.86)[0], "Verified")
        self.assertEqual(decide_status("Flood", 0.70)[0], "Verified")
        self.assertEqual(decide_status("Flood", 0.58)[0], "Needs Review")
        self.assertEqual(decide_status("Non-Flood", 0.95)[0], "Rejected")
        self.assertEqual(decide_status("Non-Flood", 0.55)[0], "Needs Review")
        self.assertEqual(decide_status("Unknown", 0)[0], "Needs Review")

    def test_flag_blocks_auto_verify(self):
        self.assertEqual(decide_status("Flood", 0.99, ["Photo is old"])[0], "Needs Review")


class TestWeather(unittest.TestCase):
    def test_uses_current_hour_not_end_of_series(self):
        times = [f"2026-12-02T{h:02d}:00" for h in range(24)] + [f"2026-12-03T{h:02d}:00" for h in range(24)]
        vals = [0.0] * 48
        vals[24 + 14], vals[24 + 13], vals[24 + 12] = 9.0, 4.0, 1.0   # rain at 12:00-14:00 today
        vals[47] = 50.0                                               # forecast at 23:00 — must be ignored
        data = {"current": {"time": "2026-12-03T14:15", "precipitation": 0.2},
                "hourly": {"time": times, "precipitation": vals}}
        out = weather_utils.parse_open_meteo(data)
        self.assertEqual(out["last_1h_mm"], 9.0)
        self.assertEqual(out["last_3h_mm"], 14.0)
        self.assertEqual(out["rainfall_mm"], 9.0)
        self.assertEqual(weather_utils.rain_category(out["rainfall_mm"]), "Heavy")

    def test_missing_data(self):
        self.assertEqual(weather_utils.parse_open_meteo({})["source"], "unavailable")

    def test_network_failure_falls_back(self):
        import requests
        with mock.patch("requests.get", side_effect=requests.ConnectionError):
            self.assertIsNone(weather_utils.get_rainfall(13, 77)["rainfall_mm"])


class TestHotspots(TempEnv):
    def test_chain_grouping_and_stable_ids(self):
        a = self.add(0, 30)
        self.add(80, 20)
        self.add(170, 10)
        self.add(290, 0)           # chain 80 m, 90 m, 120 m? -> last link is 120 m: separate
        hs = hu.compute_hotspots(now=self.now)
        sizes = sorted(h["report_count"] for h in hs)
        self.assertEqual(sizes, [1, 3])
        big = max(hs, key=lambda h: h["report_count"])
        self.assertEqual(big["hotspot_id"], a)                         # id = smallest member id
        self.add(40, 5)                                                # new report joins -> same id
        hs2 = hu.compute_hotspots(now=self.now)
        self.assertIn(a, [h["hotspot_id"] for h in hs2])

    def test_time_window_separates(self):
        self.add(0, 0)
        self.add(10, 120)          # 2 h apart -> different hotspots
        self.assertEqual(len(hu.compute_hotspots(now=self.now)), 2)

    def test_only_verified_count(self):
        self.add(0, 5)
        self.add(5, 4, status="Needs Review")
        self.add(5, 3, status="Rejected")
        hs = hu.compute_hotspots(now=self.now)
        self.assertEqual(hs[0]["report_count"], 1)

    def test_three_high_rule_fires_without_rain_data(self):
        for m in (0, 10, 20):
            self.add(m * 2, m, "High", rain=None)
        h = hu.compute_hotspots(now=self.now)[0]
        self.assertLess(h["hazard_score"], 7)          # 6.2 — v1 raised NO alert here
        self.assertEqual(h["level"], "High")
        self.assertEqual(len(alert_utils.get_active_alerts([h])), 1)

    def test_moderate_warning_exists(self):
        self.add(0, 5, "Medium", rain=5.0)
        self.add(10, 3, "Medium", rain=5.0)
        h = hu.compute_hotspots(now=self.now)[0]
        self.assertEqual((h["hazard_score"], h["level"]), (5.0, "Moderate"))
        self.assertEqual(alert_utils.get_active_alerts([h])[0]["level"], "Moderate")

    def test_low_has_no_alert(self):
        self.add(0, 5, "Low", rain=0.0)
        self.assertEqual(alert_utils.get_active_alerts(hu.compute_hotspots(now=self.now)), [])

    def test_alert_expires(self):
        for m in (0, 1, 2):
            self.add(m, 60 * 8 + m)                     # 8 h old (window is 6 h)
        self.assertEqual(alert_utils.get_active_alerts(hu.compute_hotspots(now=self.now)), [])

    def test_duplicates_attach_but_do_not_inflate(self):
        a = self.add(0, 5)
        d = self.add(3, 4, status="Duplicate", duplicate_of=a)
        h = hu.refresh_hotspots_and_scores(now=self.now)[0]
        self.assertEqual((h["report_count"], h["duplicate_count"]), (1, 1))
        self.assertEqual(db.get_report(d)["hotspot_id"], a)

    def test_refresh_persists_scores_and_clears_stale(self):
        a = self.add(0, 5)
        rej = self.add(1, 4, status="Rejected")
        hu.refresh_hotspots_and_scores(now=self.now)
        self.assertIsNotNone(db.get_report(a)["hazard_score"])
        self.assertIsNone(db.get_report(rej)["hotspot_id"])
        self.assertEqual(db.get_report(a)["alert_sent"], 0 if hu.compute_hotspots(now=self.now)[0]["level"] == "Low" else 1)


class TestAlerts(TempEnv):
    def test_telegram_sent_once_and_token_never_leaks(self):
        for m in (0, 1, 2):
            self.add(m, m)
        alerts = alert_utils.get_active_alerts(hu.compute_hotspots(now=self.now))
        env = {"TELEGRAM_BOT_TOKEN": "SECRET123", "TELEGRAM_CHAT_ID": "42"}
        with mock.patch.dict("os.environ", env), mock.patch("requests.post") as post:
            post.return_value.raise_for_status = lambda: None
            self.assertEqual(len(alert_utils.dispatch_notifications(alerts)), 1)
            self.assertEqual(len(alert_utils.dispatch_notifications(alerts)), 0)   # deduplicated
            self.assertEqual(post.call_count, 1)
        import requests
        with mock.patch.dict("os.environ", env), mock.patch("requests.post", side_effect=requests.ConnectionError("https://api.telegram.org/botSECRET123/x")):
            ok, msg = alert_utils.send_telegram_alert(alerts[0])
            self.assertFalse(ok)
            self.assertNotIn("SECRET123", msg)

    def test_no_telegram_when_unconfigured(self):
        for m in (0, 1, 2):
            self.add(m, m)
        alerts = alert_utils.get_active_alerts(hu.compute_hotspots(now=self.now))
        self.assertEqual(alert_utils.dispatch_notifications(alerts), [])


class TestImages(TempEnv):
    def test_exif_gps_and_strip(self):
        im = Image.new("RGB", (200, 200), (100, 100, 100))
        ex = im.getexif()
        gps = ex.get_ifd(0x8825)
        gps[1], gps[2], gps[3], gps[4] = "N", (13.0, 2.0, 9.0), "E", (77.0, 35.0, 49.2)
        buf = io.BytesIO()
        im.save(buf, "JPEG", exif=ex)
        data = buf.getvalue()
        lat, lon = exif_utils.extract_gps(data)
        self.assertAlmostEqual(lat, 13.0358, places=3)
        self.assertAlmostEqual(lon, 77.5970, places=3)
        rel, h, saved = image_utils.save_upload(data)
        self.assertIsNone(exif_utils.extract_gps(saved.read_bytes()))   # stored copy carries no GPS
        self.assertEqual(len(h), 16)

    def test_rejects_non_images_and_tiny(self):
        with self.assertRaises(image_utils.ImageError):
            image_utils.save_upload(b"not an image")
        with self.assertRaises(image_utils.ImageError):
            image_utils.save_upload(jpeg_bytes(size=(20, 20)))

    def test_dhash_detects_same_photo(self):
        a = Image.open(io.BytesIO(jpeg_bytes(noise_seed=1)))
        b = Image.open(io.BytesIO(jpeg_bytes(noise_seed=1))).resize((200, 150))
        c = Image.open(io.BytesIO(jpeg_bytes(noise_seed=2)))
        self.assertLessEqual(image_utils.hamming(image_utils.dhash(a), image_utils.dhash(b)), 4)
        self.assertGreater(image_utils.hamming(image_utils.dhash(a), image_utils.dhash(c)), 4)


class TestSubmitFlow(TempEnv):
    def run_submit(self, data=None, **kw):
        args = dict(photo_bytes=data or jpeg_bytes(noise_seed=5), latitude=config.DEFAULT_LAT, longitude=config.DEFAULT_LON,
                    severity="High", rainfall_choice="Heavy rain", now=self.now)
        args.update(kw)
        return report_service.submit_report(**args)

    def fake_flood(self, conf=0.9, label="Flood"):
        from ai_model.classifier import Prediction
        return mock.patch.object(report_service, "predict", return_value=Prediction(label, conf, conf if label == "Flood" else 1 - conf, "lite"))

    def test_validation_errors(self):
        for kw in (dict(photo_bytes=b""), dict(latitude=None), dict(latitude=0, longitude=0), dict(severity="Huge"), dict(photo_bytes=b"junk")):
            with self.assertRaises(report_service.ReportError):
                self.run_submit(**kw)

    def test_no_model_goes_to_review(self):
        r = self.run_submit()
        self.assertEqual(r["status"], "Needs Review")
        self.assertEqual(r["prediction"].backend, "none")

    def test_verified_and_alert_end_to_end(self):
        with self.fake_flood(0.9):
            for i in range(3):
                r = self.run_submit(data=jpeg_bytes(noise_seed=10 + i))
        self.assertEqual(r["status"], "Verified")
        self.assertEqual(r["hotspot"]["report_count"], 3)
        self.assertEqual(r["hotspot"]["level"], "High")
        self.assertEqual(len(r["alerts"]), 1)

    def test_rejected_and_low_confidence(self):
        with self.fake_flood(0.95, "Non-Flood"):
            self.assertEqual(self.run_submit()["status"], "Rejected")
        with self.fake_flood(0.58):
            self.assertEqual(self.run_submit(data=jpeg_bytes(noise_seed=77))["status"], "Needs Review")

    def test_identical_photo_resubmission_flagged(self):
        data = jpeg_bytes(noise_seed=3)
        with self.fake_flood(0.95):
            self.assertEqual(self.run_submit(data=data)["status"], "Verified")
            second = self.run_submit(data=data)
        self.assertEqual(second["status"], "Needs Review")
        self.assertTrue(any("identical" in x for x in second["reasons"]))

    def test_far_away_location_flagged(self):
        with self.fake_flood(0.95):
            r = self.run_submit(latitude=19.07, longitude=72.87)   # Mumbai
        self.assertEqual(r["status"], "Needs Review")

    def test_offline_rainfall_manual_option(self):
        import requests
        with self.fake_flood(0.9), mock.patch("requests.get", side_effect=requests.ConnectionError):
            auto = self.run_submit(rainfall_choice=report_service.AUTO_RAIN)
            manual = self.run_submit(data=jpeg_bytes(noise_seed=99), rainfall_choice="Heavy rain")
        self.assertIsNone(auto["report"]["rainfall_mm"])
        self.assertEqual((manual["report"]["rainfall_mm"], manual["report"]["rainfall_source"]), (10.0, "manual"))


class TestMigration(unittest.TestCase):
    def test_old_v1_database_is_upgraded(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.db"
            con = sqlite3.connect(path)
            con.execute("""CREATE TABLE flood_reports (report_id INTEGER PRIMARY KEY AUTOINCREMENT, photo_path TEXT,
                latitude REAL, longitude REAL, severity TEXT, description TEXT, timestamp TEXT, ai_prediction TEXT,
                ai_confidence REAL, report_status TEXT, hotspot_id INTEGER, rainfall_mm REAL, hazard_score REAL,
                alert_sent INTEGER DEFAULT 0)""")
            con.execute("INSERT INTO flood_reports (photo_path,latitude,longitude,severity,timestamp,report_status) VALUES ('a.jpg',13,77,'High','2026-12-01T10:00:00+00:00','Verified')")
            con.commit(); con.close()
            with mock.patch.object(db, "DB_PATH", path):
                db.initialize_database()
                row = db.fetch_reports()[0]
                self.assertIn("photo_hash", row)
                self.assertEqual(row["report_status"], "Verified")


class TestClassifier(TempEnv):
    """Trains the lite model on synthetic cartoons: proves orientation (Flood stays Flood) and the full train->predict path."""

    def test_train_and_predict_orientation(self):
        import subprocess
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        from make_synthetic_dataset import scene
        import random
        data = Path(self.tmp.name) / "data"
        rnd = random.Random(1)
        for name, fl in (("flood", True), ("non_flood", False)):
            (data / name).mkdir(parents=True)
            for i in range(60):
                scene(fl, rnd).save(data / name / f"{i}.jpg")
        from ai_model import train_lite
        train_lite.main(["--data", str(data)])
        from ai_model import classifier
        classifier._load_lite.cache_clear()
        self.assertEqual(classifier.choose_backend(), "lite")
        flood = classifier.predict(data / "flood" / "3.jpg")
        dry = classifier.predict(data / "non_flood" / "3.jpg")
        self.assertEqual(flood.label, "Flood")
        self.assertEqual(dry.label, "Non-Flood")
        self.assertGreater(flood.flood_probability, 0.5)
        self.assertLess(dry.flood_probability, 0.5)
        self.assertTrue(classifier.get_model_status()["ready"])

    def test_corrupt_model_does_not_crash(self):
        config.LITE_MODEL_PATH.write_bytes(b"garbage")
        from ai_model import classifier
        classifier._load_lite.cache_clear()
        p = classifier.predict(Path(self.tmp.name) / "nope.jpg")
        self.assertEqual(p.label, "Unknown")

    def test_legacy_label_order_is_handled(self):
        from ai_model import classifier
        with mock.patch.object(config, "LABELS_PATH", Path(self.tmp.name) / "labels.json"):
            config.LABELS_PATH.write_text(json.dumps(["Flood", "Non-Flood"]))   # the v1 file
            self.assertEqual(classifier._positive_label(), "Non-Flood")           # sigmoid == P(Non-Flood)
            config.LABELS_PATH.write_text(json.dumps({"positive_class": "Flood"}))
            self.assertEqual(classifier._positive_label(), "Flood")


class TestDemo(TempEnv):
    def test_demo_scenario_produces_high_and_moderate_alerts(self):
        from utils import demo_utils
        with mock.patch.object(config, "UPLOAD_DIR", Path(self.tmp.name) / "photos"):
            demo_utils.load_demo_scenario(now=self.now)
            alerts = alert_utils.get_active_alerts(hu.compute_hotspots(now=self.now))
            self.assertEqual([a["level"] for a in alerts], ["High", "Moderate"])
            demo_utils.clear_demo_data()
            self.assertEqual(db.fetch_reports(), [])


if __name__ == "__main__":
    unittest.main()
