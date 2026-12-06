"""UI smoke test. Runs every page's Python code against fake `streamlit`/`folium` modules.

It catches NameErrors, bad dict keys, formatting bugs and data-shape mistakes in the UI layer.
It can NOT check how anything looks or whether real Streamlit/Folium accept each argument — open the app for that.
"""
import io
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_core import TempEnv, jpeg_bytes  # noqa: E402


class Anything:
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return Anything()

    def __call__(self, *a, **k):
        return Anything()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(())

    def __bool__(self):
        return False

    def __getitem__(self, i):
        return Anything()


class SessionState(dict):
    __getattr__ = dict.get

    def __setattr__(self, k, v):
        self[k] = v


class FakeUpload:
    name = "flood.jpg"

    def __init__(self, data):
        self._d = data

    def getvalue(self):
        return self._d


class FakeDG:
    """Stands in for st / columns / tabs / containers."""

    def __init__(self, root):
        self.root = root

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __getattr__(self, name):
        root = self.root

        def h(*args, **kw):
            if name == "markdown":
                root.rendered.append(args[0] if args else "")
                return FakeDG(root)
            if name in ("columns",):
                spec = args[0]
                return [FakeDG(root) for _ in range(spec if isinstance(spec, int) else len(spec))]
            if name == "tabs":
                return [FakeDG(root) for _ in args[0]]
            if name in ("button", "form_submit_button"):
                return bool(args and args[0] in root.pressed)
            if name in ("checkbox", "toggle"):
                return root.session_state.get(kw.get("key"), kw.get("value", False))
            if name in ("selectbox", "radio"):
                key = kw.get("key")
                if key and key in root.session_state:
                    return root.session_state[key]
                opts = list(args[1]) if len(args) > 1 else list(kw.get("options", []))
                return opts[kw.get("index", 0) or 0] if opts else None
            if name in ("text_input", "text_area"):
                return root.session_state.get(kw.get("key"), "")
            if name == "number_input":
                return root.session_state.get(kw.get("key"), kw.get("value", 0.0))
            if name == "file_uploader":
                return FakeUpload(root.upload) if root.upload else None
            if name == "rerun":
                raise RuntimeError("RERUN")
            if name in ("container", "expander", "form", "status", "popover", "empty", "sidebar"):
                return FakeDG(root)
            return FakeDG(root)
        return h


def make_stubs(pressed=(), upload=None, session=None):
    st = types.ModuleType("streamlit")
    st.session_state = SessionState(session or {})
    st.pressed, st.upload = set(pressed), upload
    st.rendered = []
    st.query_params = {}
    dg = FakeDG(st)
    st.sidebar = FakeDG(st)
    st.cache_data = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda f: f))
    st.__getattr__ = lambda name: (_ for _ in ()).throw(AttributeError(name)) if name == "fragment" else getattr(dg, name)
    st.set_page_config = lambda **k: None
    st.bar_chart = lambda *a, **k: None
    st.markdown = dg.markdown
    for n in ("columns", "tabs", "button", "checkbox", "toggle", "selectbox", "radio", "text_input", "text_area",
              "number_input", "file_uploader", "rerun", "container", "expander", "form", "status", "markdown", "image", "toggle",
              "dataframe", "download_button", "progress", "error", "warning", "success", "info", "caption", "write",
              "divider", "form_submit_button", "metric"):
        setattr(st, n, getattr(dg, n))
    folium = types.ModuleType("folium")
    folium.__getattr__ = lambda n: Anything()
    plugins = types.ModuleType("folium.plugins")
    plugins.Fullscreen = plugins.HeatMap = lambda *a, **k: Anything()
    folium.plugins = plugins
    sf = types.ModuleType("streamlit_folium")
    sf.calls, sf.response = [], {}
    sf.st_folium = lambda *a, **k: (sf.calls.append(k), sf.response)[1]
    return {"streamlit": st, "folium": folium, "folium.plugins": plugins, "streamlit_folium": sf}


class PageSmoke(TempEnv):
    def render(self, module, stubs):
        for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            del sys.modules[m]
        with mock.patch.dict(sys.modules, stubs):
            page = __import__(f"app.{module}", fromlist=["render"])
            page.render()

    def test_all_pages_with_demo_data(self):
        from utils import demo_utils
        demo_utils.load_demo_scenario(now=self.now)
        for name in ("overview_page", "report_page", "map_page", "alerts_page"):
            with self.subTest(page=name):
                self.render(name, make_stubs())
        with self.subTest(page="admin_page"):
            self.render("admin_page", make_stubs(session={"admin_ok": True}))
        with self.subTest(page="admin_login"):
            self.render("admin_page", make_stubs())

    def test_all_pages_empty_database(self):
        for name in ("overview_page", "report_page", "map_page", "alerts_page"):
            with self.subTest(page=name):
                self.render(name, make_stubs())
        self.render("admin_page", make_stubs(session={"admin_ok": True}))

    def test_admin_actions_run(self):
        from utils import demo_utils
        from database import create_database as db
        demo_utils.load_demo_scenario(now=self.now)
        review = db.fetch_reports(status="Needs Review")[0]["report_id"]
        stubs = make_stubs(pressed={"Approve Report"}, session={"admin_ok": True})
        with self.assertRaisesRegex(RuntimeError, "RERUN"):
            self.render("admin_page", stubs)
        self.assertEqual(db.get_report(review)["report_status"], "Verified")

    def test_report_submit_then_result_view(self):
        stubs = make_stubs(pressed={"Submit Flood Report"}, upload=jpeg_bytes(noise_seed=4),
                           session={"rp_lat": 13.0358, "rp_lon": 77.597, "rp_severity": "High", "rp_rain": "Heavy rain"})
        with self.assertRaisesRegex(RuntimeError, "RERUN"):
            self.render("report_page", stubs)
        result = stubs["streamlit"].session_state["rp_result"]
        self.assertIn(result["status"], ("Needs Review", "Verified"))
        self.render("report_page", make_stubs(session={"rp_result": result}))   # renders the result card

    def test_report_submit_without_photo_shows_error(self):
        stubs = make_stubs(pressed={"Submit Flood Report"}, session={"rp_lat": 13.0, "rp_lon": 77.5})
        self.render("report_page", stubs)   # ReportError is caught and shown, no crash


if __name__ == "__main__":
    unittest.main()
