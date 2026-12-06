from datetime import timedelta

import folium
import streamlit as st

import config
from app import mapkit, ui
from app.icons import icon
from database.create_database import count_demo, fetch_reports
from utils.format_utils import rpt_id, score_text
from utils.hotspot_utils import compute_hotspots, hotspot_for_report
from utils.image_utils import thumbnail_b64
from utils.location_utils import fmt_coords
from utils.time_utils import fmt_clock, now_utc, parse_ts, time_ago
from utils.weather_utils import rain_text

RANGES = {"Last hour": 1, "Last 6 hours": 6, "Last 24 hours": 24, "Last 7 days": 168, "All time": None}
BASEMAPS = mapkit.BASEMAPS
SEV_LEVEL = {"High": "High", "Medium": "Moderate", "Low": "Low"}
CONTAINER = {"High": "#3B1219", "Moderate": "#33220B", "Low": "#0B2E1B", "Review": "#162A3A"}
ON_CONTAINER = {"High": "#FFDAD7", "Moderate": "#FFDDB8", "Low": "#C5FFC9", "Review": "#CBD5E1"}

MAP_CSS = """<style>
.leaflet-container{background:#071827;font-family:Inter,system-ui,sans-serif}
.leaflet-popup-content-wrapper{background:#0B2538;color:#F1F7FA;border:1px solid #1E425B;border-radius:12px;padding:0;overflow:hidden;box-shadow:0 8px 24px rgba(4,14,23,.6)}
.leaflet-popup-content{margin:0!important}
.leaflet-popup-tip{background:#0B2538;border:1px solid #1E425B}
a.leaflet-popup-close-button{color:#F1F7FA!important;background:rgba(7,24,39,.8);border-radius:6px;top:8px!important;right:8px!important;width:22px!important;height:22px!important;line-height:20px!important;text-align:center;padding:0!important}
.leaflet-tooltip{background:#0B2538;color:#F1F7FA;border:1px solid #1E425B;border-radius:8px}
.leaflet-control-layers,.leaflet-bar a{background:rgba(11,37,56,.92)!important;color:#F1F7FA!important;border-color:#1E425B!important}
.leaflet-control-attribution{background:rgba(7,24,39,.7)!important;color:#94A3B8!important}
.leaflet-control-attribution a{color:#22D3EE!important}
.aq-div{background:none;border:0}
</style>"""


def _cluster_icon(count, label, level):
    c = ui.LEVEL_COLOR[level]
    return folium.DivIcon(
        icon_size=(1, 1), icon_anchor=(0, 0), class_name="aq-div",
        html=f'<div style="position:absolute;left:0;top:0;transform:translate(-50%,-17px);display:flex;flex-direction:column;align-items:center;gap:4px">'
             f'<span style="width:34px;height:34px;border-radius:50%;background:{CONTAINER[level]};color:{ON_CONTAINER[level]};border:2px solid {c};'
             f'display:flex;align-items:center;justify-content:center;font:700 13px Inter,system-ui,sans-serif">{count}</span>'
             f'<span style="background:#0B2538;border:1px solid {c}99;color:#F1F7FA;padding:1px 8px;border-radius:6px;white-space:nowrap;'
             f'font:600 11px Inter,system-ui,sans-serif;max-width:150px;overflow:hidden;text-overflow:ellipsis">{ui.esc(label)}</span></div>')


def _dot_icon(level):
    c = ui.LEVEL_COLOR[level]
    return folium.DivIcon(icon_size=(1, 1), icon_anchor=(0, 0), class_name="aq-div",
                          html=f'<span style="position:absolute;left:0;top:0;transform:translate(-50%,-50%);width:12px;height:12px;border-radius:50%;'
                               f'background:{c};border:2px solid #F1F7FA;display:block"></span>')


def _popup(r, hs, level):
    b64 = thumbnail_b64(r["photo_path"], 360)
    img = (f'<img src="data:image/jpeg;base64,{b64}" style="width:100%;height:150px;object-fit:cover;display:block">'
           if b64 else '<div style="height:60px;background:#102F43"></div>')
    c = ui.LEVEL_COLOR[level]
    label = {"High": "HIGH RISK", "Moderate": "MODERATE", "Low": "LOW", "Review": "NEEDS REVIEW"}[level]
    score = (f'<span style="font:500 12px JetBrains Mono,ui-monospace,Menlo,Consolas,monospace;background:{CONTAINER[level]};color:{ON_CONTAINER[level]};padding:3px 7px;border-radius:6px">'
             f'{ui.esc(score_text(hs["hazard_score"]))}</span>') if hs else ""
    conf = (f'{r["ai_confidence"]:.0%} ({ui.esc(r.get("ai_prediction"))})'
            if r.get("ai_confidence") is not None and r.get("ai_backend") not in (None, "none") else "—")
    cell = lambda k, v: (f'<div><div style="color:#94A3B8;font-size:11px">{k}</div>'  # noqa: E731
                         f'<div style="font:500 12px JetBrains Mono,ui-monospace,Menlo,Consolas,monospace">{v}</div></div>')
    where = r.get("landmark") or fmt_coords(r["latitude"], r["longitude"])
    grid = (cell("Timestamp", ui.esc(f'{fmt_clock(r["timestamp"])} · {time_ago(r["timestamp"])}')) + cell("AI confidence", conf) +
            cell("Rainfall", ui.esc(rain_text(r.get("rainfall_mm")))) +
            cell("Hotspot count", f'{hs["report_count"]} report{"s" if hs["report_count"] != 1 else ""}' if hs else "—"))
    html = (f'<div style="width:290px;font-family:Inter,system-ui,sans-serif"><div style="position:relative">{img}'
            f'<span style="position:absolute;left:8px;bottom:8px;background:{CONTAINER[level]};color:{ON_CONTAINER[level]};border:1px solid {c}66;'
            f'padding:2px 9px;border-radius:999px;font:600 11px Inter,system-ui,sans-serif;letter-spacing:.4px">{label}</span></div>'
            f'<div style="padding:12px"><div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start">'
            f'<div><div style="font:500 11px JetBrains Mono,ui-monospace,Menlo,Consolas,monospace;color:#22D3EE">{ui.esc(rpt_id(r))}</div>'
            f'<div style="font:600 15px Manrope,Inter,system-ui,sans-serif;margin-top:2px">{ui.esc(where)}</div></div>{score}</div>'
            f'<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px 12px;margin-top:10px;padding-top:10px;border-top:1px solid #143044">{grid}</div></div></div>')
    return folium.Popup(html, max_width=300)


def _legend():
    items = [("#EF4444", "High risk"), ("#F59E0B", "Moderate risk"), ("#22C55E", "Low risk"), ("#94A3B8", "Needs review")]
    rows = "".join(f'<span style="display:inline-flex;align-items:center;gap:6px;margin-right:12px;white-space:nowrap">'
                   f'<span style="width:10px;height:10px;border-radius:50%;background:{c};display:inline-block"></span>{t}</span>' for c, t in items)
    return folium.Element(
        '<div style="position:fixed;bottom:22px;left:12px;z-index:9999;background:rgba(11,37,56,.92);backdrop-filter:blur(8px);color:#F1F7FA;'
        'padding:8px 12px;border-radius:10px;border:1px solid #1E425B;font:500 12px Inter,system-ui,sans-serif;max-width:calc(100% - 24px)">'
        f'{rows}<span style="color:#94A3B8">Circle = hotspot area</span></div>')


def build_map(reports, hotspots, basemap, show_review, show_circles, show_heat, focus=None):
    verified = [r for r in reports if r["report_status"] == "Verified"]
    review = [r for r in reports if r["report_status"] == "Needs Review"] if show_review else []
    ids = {r["report_id"] for r in verified}
    visible = [h for h in hotspots if ids & set(h["report_ids"])]
    fmap = folium.Map(location=[config.DEFAULT_LAT, config.DEFAULT_LON], zoom_start=16, control_scale=True, tiles=None)
    mapkit.add_basemaps(fmap, basemap)
    pts = []
    if show_circles:
        layer = folium.FeatureGroup(name="Hotspot areas")
        for h in visible:
            c = ui.LEVEL_COLOR[h["level"]]
            folium.Circle([h["latitude"], h["longitude"]], radius=h["radius_m"], color=c, weight=2, fill=True, fill_color=c,
                          fill_opacity=0.14, tooltip=f'{h["label"]} · {h["level"]} risk · {score_text(h["hazard_score"])}').add_to(layer)
        layer.add_to(fmap)
    layer = folium.FeatureGroup(name="Verified hotspots")
    for h in visible:
        members = [r for r in h["reports"] if r["report_id"] in ids]
        latest = max(members, key=lambda r: parse_ts(r["timestamp"]))
        name = h.get("landmark") or h["label"]
        folium.Marker([h["latitude"], h["longitude"]], icon=_cluster_icon(h["report_count"], name, h["level"]),
                      popup=_popup(latest, h, h["level"]), tooltip=f'{name} · {score_text(h["hazard_score"])}').add_to(layer)
        pts.append([h["latitude"], h["longitude"]])
        if len(members) > 1:
            for r in members:
                folium.Marker([r["latitude"], r["longitude"]], icon=_dot_icon(h["level"]), popup=_popup(r, h, h["level"]),
                              tooltip=f'{rpt_id(r)} · {r["severity"]}').add_to(layer)
    layer.add_to(fmap)
    if review:
        layer = folium.FeatureGroup(name="Needs review")
        for r in review:
            folium.Marker([r["latitude"], r["longitude"]], icon=_cluster_icon(1, "Needs review", "Review"),
                          popup=_popup(r, None, "Review"), tooltip=f'{rpt_id(r)} · awaiting review').add_to(layer)
            pts.append([r["latitude"], r["longitude"]])
        layer.add_to(fmap)
    if show_heat and verified:
        from folium.plugins import HeatMap  # loaded lazily: this plugin pulls a script from a CDN
        w = {"High": 1.0, "Medium": 0.6, "Low": 0.3}
        HeatMap([[r["latitude"], r["longitude"], w.get(r["severity"], .3)] for r in verified], name="Flood-risk heatmap",
                radius=28, blur=22).add_to(fmap)
    if focus:
        fmap.fit_bounds([[focus[0], focus[1]], [focus[0], focus[1]]], max_zoom=18)
    elif pts:
        fmap.fit_bounds(pts, padding=(40, 40), max_zoom=17 if len(pts) == 1 else 18)
    folium.LayerControl(collapsed=True).add_to(fmap)
    fmap.get_root().header.add_child(folium.Element(MAP_CSS))
    fmap.get_root().html.add_child(_legend())
    return fmap


def render():
    ss = st.session_state
    h1, h2 = st.columns([3, 1])
    with h1:
        ui.page_header("Live Flood Map", "Verified reports appear instantly. Circles show hotspot areas; colour shows risk.")
    with h2:
        if count_demo():
            st.markdown(f'<div style="text-align:right">{ui.demo_tag()}</div>', unsafe_allow_html=True)

    with st.container(key="aq_card_gis"):
        ui.md(f'<div style="display:flex;align-items:center;gap:8px;font:600 13px var(--f-body);margin-bottom:8px">{icon("layers", 16, color="#22D3EE")}GIS layer controls</div>')
        c = st.columns([1.2, 1.2, 1, 1, 1, 0.9])
        span = c[0].selectbox("Time range", list(RANGES), index=2)
        basemap = c[1].selectbox("Map base layer", list(BASEMAPS))
        show_circles = c[2].toggle("Hotspot areas", value=True)
        show_heat = c[3].toggle("Risk heatmap", value=False)
        show_review = c[4].toggle("Needs review", value=True, help="Reports waiting for admin approval, shown as grey markers")
        c[5].button("Refresh", **ui.stretch("button"))  # any interaction reruns with the latest data

    hours = RANGES[span]
    since = (now_utc() - timedelta(hours=hours)) if hours else None
    reports = fetch_reports(statuses=("Verified", "Needs Review"))
    if since:
        reports = [r for r in reports if (parse_ts(r["timestamp"]) or since) >= since]
    hotspots = compute_hotspots()
    rid = {r["report_id"] for r in reports}
    visible = [h for h in hotspots if rid & set(h["report_ids"])]

    focus = ss.get("map_focus")
    if focus:
        f1, f2 = st.columns([4, 1])
        f1.caption(f"Focused on {focus['label']} — {focus['name']}")
        if f2.button("Clear focus", **ui.stretch("button")):
            ss.pop("map_focus", None)
            st.rerun()

    n_ver = sum(r["report_status"] == "Verified" for r in reports)
    n_rev = sum(r["report_status"] == "Needs Review" for r in reports)
    if not n_ver:
        msg = (f"No verified reports in this time range yet. {n_rev} report{'s are' if n_rev != 1 else ' is'} waiting for admin approval"
               + (" and shown as grey markers." if show_review else " — turn on “Needs review” to see them.")) if n_rev else \
              "No reports in this time range yet. The map is centred on the pilot area; try a longer range or submit a report."
        st.info(msg)
    else:
        st.caption(f"{n_ver} verified · {n_rev} awaiting review{' (grey)' if show_review and n_rev else ''}")
    left, right = st.columns([3, 1.15], gap="medium")
    with left:
        fm = build_map(reports, hotspots, basemap, show_review, show_circles, show_heat,
                       focus=(focus["lat"], focus["lon"]) if focus else None)
        key = mapkit.stable_key("main_map", span, basemap, show_circles, show_heat, show_review, focus and (focus["lat"], focus["lon"]),
                                tuple((r["report_id"], r["report_status"], r["severity"]) for r in reports))
        ui.show_map(fm, height=640, key=key)
        st.caption("Click a marker for the photo and details. Use the layers control (top right of the map) to switch layers.")
    with right:
        cards = []
        for h in sorted(visible, key=lambda x: -x["hazard_score"])[:8]:
            link = (f'https://www.openstreetmap.org/?mlat={h["latitude"]:.5f}&mlon={h["longitude"]:.5f}#map=18/{h["latitude"]:.5f}/{h["longitude"]:.5f}')
            cards.append(ui.hotspot_card(h).replace("</article>", f'<a class="aq-link" href="{link}" target="_blank" rel="noopener">'
                                                    f'Open in OpenStreetMap {icon("external-link", 12)}</a></article>'))
        body = "".join(cards) if cards else ui.empty_html("map-pin", "No hotspots", "Nothing in this range yet.")
        st.markdown(ui.card("Hotspots", f'<div style="display:flex;flex-direction:column;gap:12px">{body}</div>',
                            f"{len(visible)} in range · updated {fmt_clock()}"), unsafe_allow_html=True)
    ui.disclaimer()
