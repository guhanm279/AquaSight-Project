"""AquaSight — run with:  streamlit run app/main.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="AquaSight · Flood Intelligence", page_icon="💧", layout="wide",
                   initial_sidebar_state="auto")

import config  # noqa: E402
from ai_model.classifier import get_model_status  # noqa: E402
from app import admin_page, alerts_page, map_page, overview_page, report_page, ui  # noqa: E402
from app.icons import icon  # noqa: E402
from database.create_database import count_by_status, initialize_database  # noqa: E402
from utils.alert_utils import get_active_alerts, telegram_configured  # noqa: E402

PAGES = {
    "Overview": overview_page,
    "Report Flood": report_page,
    "Live Flood Map": map_page,
    "Alerts & Warnings": alerts_page,
    "Admin Panel": admin_page,
}
SLUG = {name: slug for name, _, slug in ui.NAV}
BY_SLUG = {slug: name for name, slug in SLUG.items()}
AI_SHORT = {"keras": "MobileNetV2", "lite": "Lite model", "none": "No model"}


def _row(label, value, dot):
    return (f'<div class="aq-side-row"><span class="k">{ui.esc(label)}</span>'
            f'<span class="v"><span class="aq-dot" style="background:{dot}"></span>{ui.esc(value)}</span></div>')


def main():
    initialize_database()
    ui.inject_css()
    ss = st.session_state
    if "nav" not in ss:  # first load: honour ?page=map etc.
        ss["nav"] = BY_SLUG.get(st.query_params.get("page", ""), "Overview")
    if ss["nav"] not in PAGES:
        ss["nav"] = "Overview"

    alerts = get_active_alerts()
    names = list(PAGES)
    label = lambda n: f"{n}  ({len(alerts)})" if n == "Alerts & Warnings" and alerts else n  # noqa: E731
    with st.sidebar:
        st.markdown(ui.brand_html(), unsafe_allow_html=True)
        st.radio("Navigate", names, key="nav", format_func=label, label_visibility="collapsed")
        m = get_model_status()
        total = sum(count_by_status().values())
        ui.md('<div class="aq-side-card">'
              + _row("Database", f"Online · {total}", "#22C55E")
              + _row("AI verification", AI_SHORT[m["backend"]], "#22D3EE" if m["ready"] else "#F59E0B")
              + _row("Telegram", "Connected" if telegram_configured() else "Off", "#22C55E" if telegram_configured() else "#94A3B8")
              + '</div>')
        who = ss.get("admin_user") if ss.get("admin_ok") else None
        ui.md(f'<div class="aq-user"><div class="av">{icon("shield-check" if who else "eye", 16)}</div><div>'
              f'<div class="a">{ui.esc(who) if who else "Public view"}</div>'
              f'<div class="b">{"Administrator" if who else "Sign in from Admin Panel"}</div></div></div>')
        ui.md(ui.telegram_updates_link())

    slug = SLUG[ss["nav"]]
    if st.query_params.get("page") != slug:
        st.query_params["page"] = slug
    ui.topbar(len(alerts))
    PAGES[ss["nav"]].render()


main()
