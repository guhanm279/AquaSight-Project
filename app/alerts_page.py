import streamlit as st

import config
from app import ui
from app.icons import icon
from database.create_database import alert_already_sent, count_demo
from utils.alert_utils import get_active_alerts, telegram_configured
from utils.format_utils import score_text
from utils.hotspot_utils import compute_hotspots
from utils.time_utils import time_ago


def _locate(h):
    st.session_state["map_focus"] = {"lat": h["latitude"], "lon": h["longitude"], "label": h["label"],
                                     "name": h.get("landmark") or h["label"]}
    st.session_state["nav"] = "Live Flood Map"


@ui.live(15)
def _live_line():
    hs = compute_hotspots()
    alerts = get_active_alerts(hs)
    high = sum(a["level"] == "High" for a in alerts)
    mod = len(alerts) - high
    low = sum(1 for h in hs if h["active"] and h["level"] == "Low")
    dot = '<span class="aq-live-dot"></span>' if high else '<span class="aq-dot" style="background:#22C55E"></span>'
    title = "Live alert feed active" if alerts else "Live alert feed active — no active alerts"
    ui.md(f'<div class="aq-statline"><div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px">{dot}'
          f'<b style="font:600 13px var(--f-body)">{ui.esc(title)}</b>'
          f'<span style="color:#94A3B8;font:400 13px var(--f-body)">· {high} High-risk · {mod} Moderate · {low} Lower-risk zone{"s" if low != 1 else ""}</span></div>'
          f'{ui.demo_tag() if count_demo() else ""}</div>')


def _grid(alerts, prefix):
    for i in range(0, len(alerts), 2):
        cols = st.columns(2, gap="medium")
        for col, a in zip(cols, alerts[i:i + 2]):
            with col:
                st.markdown(ui.alert_card(a, telegram_sent=alert_already_sent(a["hotspot_id"], "High", "telegram")), unsafe_allow_html=True)
                with st.expander(f"Reports behind {a['label']}"):
                    st.markdown(f'<div class="aq-rows">{"".join(ui.report_row(r) for r in a["reports"])}</div>', unsafe_allow_html=True)
                st.button("Locate on map", key=f"{prefix}_loc_{a['hotspot_id']}", on_click=_locate, args=(a,), **ui.stretch("button"))


def render():
    hotspots = compute_hotspots()
    alerts = get_active_alerts(hotspots)
    h1, h2 = st.columns([3, 1.4])
    with h1:
        ui.page_header("Alerts & Warnings", "Emergency flood intelligence, trigger diagnostics and public safety advisories.")
    with h2:
        st.markdown('<div style="text-align:right">' + (ui.tag("Telegram broadcast: connected", "teal", "send") if telegram_configured()
                                                       else ui.tag("Telegram broadcast: not configured", "neutral", "send")) + '</div>',
                    unsafe_allow_html=True)
    _live_line()

    high = [a for a in alerts if a["level"] == "High"]
    mod = [a for a in alerts if a["level"] == "Moderate"]
    ui.section_title("Active high-risk alerts", "alert-octagon", "#EF4444")
    if high:
        _grid(high, "h")
    else:
        ui.empty_state("check-circle", "No high-risk alerts", f"A hotspot becomes high risk at a hazard score of {config.ALERT_SCORE:g} or more, "
                                                               f"or with {config.ALERT_HIGH_REPORTS}+ High-severity reports within {config.HOTSPOT_WINDOW_MIN} minutes.")
    ui.section_title("Moderate warnings", "alert-triangle", "#F59E0B")
    if mod:
        _grid(mod, "m")
    else:
        ui.empty_state("check-circle", "No moderate warnings", "Nothing in the moderate band right now.")

    past = sorted([h for h in hotspots if not (h["active"] and h["level"] in ("High", "Moderate"))], key=lambda x: x["last_time"], reverse=True)[:15]
    ui.section_title("Earlier / lower-risk hotspots", "check-circle", "#22C55E")
    if past:
        rows = []
        for h in past:
            state = "Expired" if (h["level"] != "Low" and not h["active"]) else "Monitoring"
            rows.append(f'<article><div class="aq-row-l"><div class="aq-thumb ph" style="width:56px;height:40px">{icon("map-pin", 18)}</div><div class="b">'
                        f'<div style="display:flex;gap:8px;align-items:center"><span class="aq-id">{ui.esc(h["label"])}</span>{ui.badge(state, "review")}</div>'
                        f'<h3>{ui.esc(h.get("landmark") or h["label"])}</h3><p>{h["report_count"]} report{"s" if h["report_count"] != 1 else ""} · '
                        f'last {ui.esc(time_ago(h["last_timestamp"]))} · {ui.esc(score_text(h["hazard_score"]))}</p></div></div>'
                        f'<div class="aq-row-r">{ui.level_badge(h["level"])}</div></article>')
        st.markdown(f'<div class="aq-card"><div class="aq-rows">{"".join(rows)}</div></div>', unsafe_allow_html=True)
    else:
        ui.empty_state("map-pin", "Nothing earlier", "Past and lower-risk hotspots are listed here.")
    st.caption(f"Alerts clear automatically {config.ACTIVE_WINDOW_HOURS:g} hours after their newest report.")
    ui.disclaimer()
