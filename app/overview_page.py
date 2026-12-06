from datetime import timedelta

import streamlit as st

import config
from ai_model.classifier import get_model_status
from app import ui
from app.icons import icon
from database.create_database import count_by_status, count_demo, fetch_reports
from utils.alert_utils import get_active_alerts, telegram_configured
from utils.hotspot_utils import compute_hotspots
from utils.stats_utils import hourly_counts
from utils.time_utils import fmt_clock, now_utc, to_iso


@ui.live(15)
def _live_banner():
    ui.status_banner(get_active_alerts())


def chart_html(counts):
    peak = max(n for _, n in counts)
    bars = []
    for t, n in counts:
        r = n / peak if peak else 0
        if n == 0:
            style = "height:2px;background:#143044"
        else:
            color = "rgba(20,184,166,.45)" if r < .34 else ("rgba(20,184,166,.85)" if r < .67 else "#22D3EE")
            style = f"height:{max(8, r * 100):.0f}%;background:{color}"
        bars.append(f'<div title="{t:%H:%M} · {n} report{"s" if n != 1 else ""}"><i style="{style}"></i></div>')
    when = next(t for t, n in counts[::-1] if n == peak) if peak else None
    chip = f"Peak: {peak} report{'s' if peak != 1 else ''} @ {when:%H:00}" if peak else "No reports in the last 24 h"
    axis = f'<span>-24h</span><span>-18h</span><span>-12h</span><span>-6h</span><span>Now ({esc_t()})</span>'
    body = (f'<div class="aq-chart"><div class="aq-bars" role="img" aria-label="Bar chart of flood reports per hour over the last 24 hours">'
            f'{"".join(bars)}</div><div class="aq-axis">{axis}</div></div>')
    return ui.card("Reports per hour (last 24 hours)", body, "All submitted reports, by hour of submission",
                   f'<span class="aq-pill">{ui.esc(chip)}</span>')


def esc_t():
    return ui.esc(fmt_clock())


def system_status_html():
    m = get_model_status()
    ai = ui.badge("OPERATIONAL", "low") if m["ready"] else ui.badge("NO MODEL", "mod")
    tg = ui.badge("CONNECTED", "low") if telegram_configured() else ui.badge("NOT CONFIGURED", "review")
    met = m["metrics"]
    extra = f'<div class="d" style="margin:-2px 0 8px;font-size:12px;color:#94A3B8">{ui.esc(m["name"])}' + \
        (f' · test F1 {met["f1"]:.2f}, false-alert rate {met["false_alert_rate"]:.0%}' if met.get("f1") is not None else "") + "</div>"
    body = (f'<div class="aq-stat"><span>Flood vision classifier</span>{ai}</div>{extra}'
            f'<div class="aq-stat"><span>Spatial clustering engine</span>{ui.badge("ACTIVE", "low")}</div>'
            f'<div class="aq-stat"><span>Telegram alert bot</span>{tg}</div>')
    return ui.card("AI model & system status", body)


def thresholds_html():
    rows = [("High risk alert", f"Score ≥ {config.ALERT_SCORE:g} / 10", "high"),
            ("Moderate warning", f"Score {config.MODERATE_SCORE:g} – {config.ALERT_SCORE - 0.1:.1f}", "mod"),
            ("Low / monitoring", f"Score < {config.MODERATE_SCORE:g}", "low")]
    body = "".join(f'<div class="aq-stat"><span>{ui.esc(a)}</span><span class="aq-score {k}">{ui.esc(b)}</span></div>' for a, b, k in rows)
    note = (f'<p class="d" style="margin:10px 0 0">A hotspot also becomes high risk when {config.ALERT_HIGH_REPORTS}+ High-severity '
            f'verified reports arrive within {config.HOTSPOT_WINDOW_MIN} minutes. Verified reports within {config.HOTSPOT_RADIUS_M} m group into one hotspot.</p>')
    return ui.card("Alert thresholds", body + note,
                   "Composite score = severity (40%) + verified report density (30%) + rainfall (30%).")


def how_html():
    steps = [("camera", "t", "1. Citizen report", "Photo, GPS pin and severity logged in under 60 seconds."),
             ("cpu", "c", "2. AI verification", "Vision model scores flood presence; unsure cases go to a human."),
             ("map-pin", "t", "3. Live mapping", "Reports cluster spatially into dynamic hazard hotspots."),
             ("bell-ring", "c", "4. Early alerts", "Website and optional Telegram warnings trigger at threshold.")]
    body = "".join(f'<div class="aq-how"><div class="ic {c}">{icon(i, 16)}</div><div><b>{ui.esc(t)}</b><span>{ui.esc(d)}</span></div></div>'
                   for i, c, t, d in steps)
    return ui.card("How AquaSight works", body)


def render():
    hotspots = compute_hotspots()
    alerts = get_active_alerts(hotspots)
    counts = count_by_status()
    demo = count_demo() > 0
    day = fetch_reports(since_iso=to_iso(now_utc() - timedelta(hours=24)))

    h1, h2 = st.columns([2.6, 1.4])
    with h1:
        ui.page_header("Urban Flood Intelligence", "Monitor waterlogging reports, identify emerging hotspots and respond faster.")
    with h2:
        if demo:
            st.markdown(f'<div style="text-align:right;margin-bottom:6px">{ui.demo_tag()}</div>', unsafe_allow_html=True)
        st.button("Report a flood", type="primary", **ui.stretch("button"), on_click=ui.go, args=("Report Flood",))

    _live_banner()
    if alerts:
        st.button("Inspect active alerts →", on_click=ui.go, args=("Alerts & Warnings",))

    total = sum(counts.values())
    high_n = sum(a["level"] == "High" for a in alerts)
    mod_n = len(alerts) - high_n
    live_hs = [h for h in hotspots if h["active"]]
    peak = max(live_hs, key=lambda h: h["hazard_score"], default=None)
    k = st.columns(5)
    with k[0]:
        ui.kpi("Total reports", len(day), "Last 24 hours", "file-text")
    with k[1]:
        v = counts.get("Verified", 0)
        ui.kpi("Verified reports", v, f"{v / total:.1%} AI + admin verified" if total else "—", "check-circle", "#22C55E", "#C5FFC9")
    with k[2]:
        ui.kpi("Needs review", counts.get("Needs Review", 0), "In admin triage queue", "eye", "#F59E0B", "#FFDDB8")
    with k[3]:
        ui.kpi("Active alerts", len(alerts), f"{high_n} High · {mod_n} Moderate" if alerts else "None active", "siren", "#EF4444",
               "#FFDAD7" if alerts else None)
    with k[4]:
        ui.kpi("Peak hazard score", f"{peak['hazard_score']:.1f}" if peak else "—",
               (peak.get("landmark") or peak["label"]) if peak else "No active hotspots", "gauge", "#EF4444" if peak and peak["level"] == "High" else "#22D3EE",
               unit="/ 10" if peak else "")

    left, right = st.columns([2, 1], gap="large")
    with left:
        shown = sorted(live_hs, key=lambda h: -h["hazard_score"])[:6]
        body = (f'<div class="aq-grid2">{"".join(ui.hotspot_card(h) for h in shown)}</div>' if shown else
                ui.empty_html("check-circle", "All clear", "No active hotspots. When verified reports cluster, they appear here ranked by hazard score."))
        st.markdown(ui.card("Active flood alerts & hotspots", body, "Real-time clustered waterlogging zones ranked by composite hazard score."),
                    unsafe_allow_html=True)
        b1, b2, _ = st.columns([1, 1, 2])
        b1.button("View on map", **ui.stretch("button"), on_click=ui.go, args=("Live Flood Map",))
        b2.button("Open all alerts", **ui.stretch("button"), on_click=ui.go, args=("Alerts & Warnings",))
        st.markdown(chart_html(hourly_counts(day)), unsafe_allow_html=True)
        st.markdown(ui.reports_card("Latest verified reports", fetch_reports(status="Verified", limit=5)), unsafe_allow_html=True)
    with right:
        st.markdown(how_html() + system_status_html() + thresholds_html(), unsafe_allow_html=True)
    ui.disclaimer()
