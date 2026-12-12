"""Tests for the Deep-Ocean design integration: formats, HTML safety/structure, nav, new service options."""
import re
import sys
import types
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datetime import timedelta  # noqa: E402

import config  # noqa: E402
from database import create_database as db  # noqa: E402
from tests.test_core import TempEnv, jpeg_bytes  # noqa: E402
from tests.test_pages_smoke import make_stubs  # noqa: E402
from utils import report_service  # noqa: E402
from utils.format_utils import rpt_id, score_text  # noqa: E402
from utils.location_utils import fmt_coords  # noqa: E402
from utils.stats_utils import hourly_counts  # noqa: E402
from utils.time_utils import fmt_clock, now_utc, time_ago, to_iso  # noqa: E402

VOID = {"img", "br", "hr", "input", "meta", "link"}


def import_app(module):
    """Import an app module against the fake streamlit (the real one isn't needed to test pure helpers)."""
    for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[m]
    with mock.patch.dict(sys.modules, make_stubs()):
        return __import__(f"app.{module}", fromlist=["x"])


class Balance(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.errors = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unexpected </{tag}> (open: {self.stack[-3:]})")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
        else:
            self.stack.pop()


def balanced(fragment):
    p = Balance()
    p.feed(fragment)
    p.close()
    return p.errors + [f"unclosed <{t}>" for t in p.stack]


class TestFormats(unittest.TestCase):
    def test_time_ago_compact(self):
        now = now_utc()
        t = lambda **k: to_iso(now - timedelta(**k))  # noqa: E731
        self.assertEqual(time_ago(t(seconds=10), now), "just now")
        self.assertEqual(time_ago(t(minutes=6), now), "6m ago")
        self.assertEqual(time_ago(t(hours=3), now), "3h ago")
        self.assertEqual(time_ago(t(days=2), now), "2d ago")

    def test_clock_is_24h_with_zone(self):
        self.assertRegex(fmt_clock(), r"^\d{2}:\d{2} \S+$")

    def test_coords_and_ids(self):
        self.assertEqual(fmt_coords(19.076, 72.8777), "19.0760° N, 72.8777° E")
        self.assertEqual(fmt_coords(-33.8688, -70.5), "33.8688° S, 70.5000° W")
        self.assertRegex(rpt_id({"report_id": 842, "timestamp": to_iso(now_utc())}), r"^RPT-\d{4}-0842$")
        self.assertEqual(score_text(8.4), "8.4 / 10")
        self.assertEqual(score_text(None), "—")

    def test_hourly_counts(self):
        now = now_utc()
        reps = [{"timestamp": to_iso(now)}, {"timestamp": to_iso(now - timedelta(minutes=1))},
                {"timestamp": to_iso(now - timedelta(hours=5))}, {"timestamp": to_iso(now - timedelta(hours=30))}]
        out = hourly_counts(reps, now)
        self.assertEqual(len(out), 24)
        self.assertEqual(sum(n for _, n in out), 3)          # the 30 h-old report is outside the window
        self.assertEqual(out[-1][0] > out[0][0], True)       # oldest first


class TestService(TempEnv):
    def test_manual_rainfall_override_validated_and_used(self):
        kw = dict(photo_bytes=jpeg_bytes(noise_seed=21), latitude=config.DEFAULT_LAT, longitude=config.DEFAULT_LON,
                  severity="High", now=self.now)
        r = report_service.submit_report(**kw, rainfall_override_mm=12.5)
        self.assertEqual((r["report"]["rainfall_mm"], r["report"]["rainfall_source"]), (12.5, "manual"))
        for bad in (-1, 500, "abc"):
            with self.assertRaises(report_service.ReportError):
                report_service.submit_report(**{**kw, "photo_bytes": jpeg_bytes(noise_seed=22)}, rainfall_override_mm=bad)

    def test_database_schema_initialised_once(self):
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as gc:
            db.fetch_reports()
            first = gc.call_count
            db.fetch_reports()
            db.fetch_reports()
            self.assertEqual(gc.call_count - first, 2)       # one connection per query, no repeated DDL connection

    def test_wal_enabled(self):
        con = db.get_connection()
        try:
            self.assertEqual(con.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
        finally:
            con.close()


class TestRenderedHtml(TempEnv):
    def render_all(self, session=None):
        import importlib
        from tests.test_pages_smoke import PageSmoke  # reuse the module-purging render helper
        out = []
        for name in ("overview_page", "report_page", "map_page", "alerts_page"):
            stubs = make_stubs(session=session)
            PageSmoke.render(self, name, stubs)
            out += stubs["streamlit"].rendered
        stubs = make_stubs(session={"admin_ok": True, **(session or {})})
        PageSmoke.render(self, "admin_page", stubs)
        out += stubs["streamlit"].rendered
        return out

    def test_every_html_fragment_is_balanced(self):
        from utils import demo_utils
        demo_utils.load_demo_scenario(now=self.now)
        chunks = self.render_all()
        self.assertGreater(len(chunks), 20)
        bad = {}
        for c in chunks:
            if c.lstrip().startswith("<style") or "<" not in c:
                continue
            e = balanced(c)
            if e:
                bad[c[:90]] = e
        self.assertEqual(bad, {})

    def test_user_text_is_escaped_everywhere(self):
        evil = '<img src=x onerror=alert(1)><script>alert(2)</script>'
        db.insert_report({"photo_path": "x.jpg", "latitude": config.DEFAULT_LAT, "longitude": config.DEFAULT_LON, "severity": "High",
                          "timestamp": to_iso(self.now), "ai_prediction": "Flood", "ai_confidence": .9, "report_status": "Verified",
                          "rainfall_mm": 10.0, "landmark": evil, "description": evil})
        db.insert_report({"photo_path": "y.jpg", "latitude": config.DEFAULT_LAT, "longitude": config.DEFAULT_LON, "severity": "Low",
                          "timestamp": to_iso(self.now), "ai_prediction": "Flood", "ai_confidence": .6, "report_status": "Needs Review",
                          "landmark": evil, "description": evil})
        from utils.hotspot_utils import refresh_hotspots_and_scores
        refresh_hotspots_and_scores(now=self.now)
        html = "\n".join(self.render_all())
        self.assertNotIn("<script>alert", html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;img src=x", html)

    def test_risk_colours_only_for_risk(self):
        """Design rule: red/amber/green are reserved for severity & alerts — the hourly chart must not use them."""
        overview_page = import_app("overview_page")
        html = overview_page.chart_html([(now_utc() - timedelta(hours=i), i % 4) for i in range(24)])
        for forbidden in ("#EF4444", "#F59E0B", "#22C55E"):
            self.assertNotIn(forbidden, html)

    def test_empty_chart_has_placeholder_not_fake_numbers(self):
        overview_page = import_app("overview_page")
        html = overview_page.chart_html([(now_utc() - timedelta(hours=i), 0) for i in range(24)])
        self.assertIn("No reports in the last 24 h", html)


class TestMaps(TempEnv):
    """Regression tests for 'the map isn't working'."""

    def render(self, module, stubs):
        from tests.test_pages_smoke import PageSmoke
        PageSmoke.render(self, module, stubs)

    def review_only_report(self):
        return db.insert_report({"photo_path": "x.jpg", "latitude": config.DEFAULT_LAT, "longitude": config.DEFAULT_LON, "severity": "High",
                                 "timestamp": to_iso(self.now), "ai_prediction": "Flood", "ai_confidence": .6,
                                 "report_status": "Needs Review"})

    def test_live_map_renders_even_with_no_reports_at_all(self):
        stubs = make_stubs()
        self.render("map_page", stubs)
        self.assertEqual(len(stubs["streamlit_folium"].calls), 1)

    def test_live_map_renders_when_everything_is_awaiting_review(self):
        """No trained model => every report is 'Needs Review'. v3.0 showed no map at all in that case."""
        self.review_only_report()
        stubs = make_stubs()
        self.render("map_page", stubs)
        self.assertEqual(len(stubs["streamlit_folium"].calls), 1)

    def test_needs_review_toggle_defaults_on(self):
        import re
        src = (Path(__file__).resolve().parents[1] / "app" / "map_page.py").read_text()
        self.assertRegex(src, r'toggle\("Needs review", value=True')

    def test_picker_tap_moves_pin_and_redraws(self):
        stubs = make_stubs(session={"rp_lat": config.DEFAULT_LAT, "rp_lon": config.DEFAULT_LON})
        stubs["streamlit_folium"].response = {"last_clicked": {"lat": 13.05, "lng": 77.61}}
        with self.assertRaisesRegex(RuntimeError, "RERUN"):         # a rerun is requested so the pin is redrawn
            self.render("report_page", stubs)
        self.assertEqual((stubs["streamlit"].session_state["rp_lat"], stubs["streamlit"].session_state["rp_lon"]), (13.05, 77.61))
        # next run: the same stored click must not loop, and the map gets a NEW key (forces a fresh mount at the new spot)
        first_key = stubs["streamlit_folium"].calls[0]["key"]
        stubs2 = make_stubs(session=dict(stubs["streamlit"].session_state))
        stubs2["streamlit_folium"].response = {"last_clicked": {"lat": 13.05, "lng": 77.61}}
        self.render("report_page", stubs2)
        self.assertNotEqual(stubs2["streamlit_folium"].calls[0]["key"], first_key)
        self.assertEqual(stubs2["streamlit_folium"].calls[0]["center"], [13.05, 77.61])

    def test_device_gps_recentres_the_picker(self):
        stubs = make_stubs(session={"rp_use_geo": True, "rp_lat": config.DEFAULT_LAT, "rp_lon": config.DEFAULT_LON})
        mod = types.ModuleType("streamlit_js_eval")
        mod.get_geolocation = lambda *a, **k: {"coords": {"latitude": 12.9716, "longitude": 77.5946, "accuracy": 20}}
        stubs["streamlit_js_eval"] = mod
        self.render("report_page", stubs)
        ss = stubs["streamlit"].session_state
        self.assertEqual((ss["rp_lat"], ss["rp_lon"]), (12.9716, 77.5946))
        self.assertEqual(stubs["streamlit_folium"].calls[0]["center"], [12.9716, 77.5946])

    def test_gps_denied_does_not_crash(self):
        stubs = make_stubs(session={"rp_use_geo": True})
        mod = types.ModuleType("streamlit_js_eval")
        mod.get_geolocation = lambda *a, **k: {"error": {"code": 1, "message": "User denied Geolocation"}}
        stubs["streamlit_js_eval"] = mod
        self.render("report_page", stubs)

    def test_tiles_are_explicit_urls_and_no_cdn_only_plugins(self):
        stubs = make_stubs()
        layers = []
        stubs["folium"].TileLayer = lambda **k: (layers.append(k), type("T", (), {"add_to": lambda self, m: None})())[1]
        for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            del sys.modules[m]
        with mock.patch.dict(sys.modules, stubs):
            from app import mapkit
            mapkit.add_basemaps(object(), "Street map")
        self.assertEqual(len(layers), 3)
        for k in layers:
            self.assertTrue(k["tiles"].startswith("https://") and "{z}" in k["tiles"] and k["attr"])
        self.assertEqual([k["show"] for k in layers], [False, True, False])
        src = "".join((Path(__file__).resolve().parents[1] / "app" / f).read_text() for f in ("map_page.py", "report_page.py", "mapkit.py"))
        for banned in ("Fullscreen", "folium.Icon(", 'tiles="CartoDB', 'tiles="OpenStreetMap"'):
            self.assertNotIn(banned, src)

    def test_stable_key_changes_with_content(self):
        mk = import_app("mapkit")
        self.assertEqual(mk.stable_key("a", 1, 2), mk.stable_key("a", 1, 2))
        self.assertNotEqual(mk.stable_key("a", 1, 2), mk.stable_key("a", 1, 3))


class TestShell(TempEnv):
    def run_main(self, session=None, params=None):
        import runpy
        stubs = make_stubs(session=session)
        stubs["streamlit"].query_params = dict(params or {})
        for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            del sys.modules[m]
        with mock.patch.dict(sys.modules, stubs):
            runpy.run_path(str(Path(__file__).resolve().parents[1] / "app" / "main.py"), run_name="__main__")
        return stubs["streamlit"]

    def test_every_page_renders_via_main(self):
        from utils import demo_utils
        demo_utils.load_demo_scenario(now=self.now)
        for nav in ("Overview", "Report Flood", "Live Flood Map", "Alerts & Warnings", "Admin Panel"):
            with self.subTest(nav=nav):
                self.run_main(session={"nav": nav})

    def test_query_param_selects_page_and_url_follows_nav(self):
        st = self.run_main(params={"page": "map"})
        self.assertEqual(st.session_state["nav"], "Live Flood Map")
        st = self.run_main(session={"nav": "Alerts & Warnings"}, params={"page": "overview"})
        self.assertEqual(st.query_params["page"], "alerts")
        st = self.run_main(params={"page": "nonsense"})
        self.assertEqual(st.session_state["nav"], "Overview")

    def test_css_has_nav_icons_and_tokens(self):
        ui = import_app("ui")
        ui._css.cache_clear()
        css = ui._css()
        for token in ("#071827", "#0B2538", "#102F43", "#14B8A6", "#22D3EE", "Manrope", "JetBrains Mono"):
            self.assertIn(token, css)
        self.assertEqual(len(re.findall(r"label:nth-of-type\(\d\)\{--ico:url", css)), 5)
        self.assertNotIn("\n", css)
        self.assertNotIn('[data-testid="stToolbar"]{display:none', css)
        self.assertIn('[data-testid="stAppDeployButton"]{display:none', css)

    def test_telegram_updates_link_uses_public_channel(self):
        ui = import_app("ui")
        link = ui.telegram_updates_link()
        self.assertIn('href="https://t.me/AquaSightFloodAlertBot"', link)
        self.assertIn('target="_blank" rel="noopener noreferrer"', link)
        self.assertIn("Receive city flood updates", link)


if __name__ == "__main__":
    unittest.main()
