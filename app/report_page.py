import folium
import streamlit as st

import config
from ai_model.classifier import get_model_status
from app import mapkit, ui
from app.icons import icon
from utils.alert_utils import ADVICE
from utils.exif_utils import extract_gps
from utils.format_utils import rpt_id, score_text
from utils.image_utils import resolve
from utils.location_utils import fmt_coords
from utils.report_service import AUTO_RAIN, ReportError, submit_report
from utils.weather_utils import rain_text

SEVERITY = {
    "Low": "**LOW** — Water on the road, vehicles can pass normally.",
    "Medium": "**MEDIUM** — Water covers the kerb, traffic is slowing down.",
    "High": "**HIGH** — Road blocked, vehicles stalling, deep water.",
}
DEFAULT_NOTE = "Default pilot-area location. Tap the map to move the pin to where the water is."


def _init():
    ss = st.session_state
    ss.setdefault("rp_lat", float(config.DEFAULT_LAT))
    ss.setdefault("rp_lon", float(config.DEFAULT_LON))
    ss.setdefault("rp_n", 0)               # bumping this resets the uploader after a submit
    ss.setdefault("rp_loc_note", DEFAULT_NOTE)
    ss.setdefault("rp_result", None)


def _reset():
    ss = st.session_state
    ss["rp_n"] += 1
    ss["rp_result"] = None
    ss["rp_loc_note"] = DEFAULT_NOTE
    ss["rp_request_correction"] = False
    ss["rp_correction_note"] = ""
    for k in ("rp_exif_sig", "rp_click_applied", "rp_geo_applied"):
        ss.pop(k, None)


def _picker(lat, lon):
    m = folium.Map(location=[lat, lon], zoom_start=17, control_scale=True, tiles=None)
    mapkit.add_basemaps(m, "Dark Ocean GIS")
    folium.Marker([lat, lon], tooltip="Flood location", icon=mapkit.pin_icon("#14B8A6")).add_to(m)
    return m


def _result_view(res):
    status, pred, rep, h = res["status"], res["prediction"], res["report"], res["hotspot"]
    kind = {"Verified": "low", "Needs Review": "mod", "Rejected": "high"}.get(status, "mod")
    title = {"Verified": "Flood confirmed and mapped" + (f" to hotspot {h['label']}" if h else ""),
             "Needs Review": "Report received — queued for human review",
             "Rejected": "Photo doesn't appear to show flooding"}[status]
    sub = {"Verified": "Thank you — this report is now visible on the live map.",
           "Needs Review": "It shows as a grey “Needs review” marker on the Live Flood Map and becomes a verified hotspot marker once an administrator approves it.",
           "Rejected": "It was not added to the map. If this was a mistake, submit a clearer photo."}[status]
    conf = f"{pred.confidence:.0%}" if pred.backend != "none" else "—"
    tiles = [("AI prediction", pred.label if pred.backend != "none" else "No model"),
             ("Hotspot", f"{h['label']} · {h['report_count']} report{'s' if h['report_count'] != 1 else ''}" if h else "—"),
             ("Hazard score", score_text(h["hazard_score"]) if h else "—"),
             ("Rainfall", rain_text(rep["rainfall_mm"]))]
    tile_html = "".join(f'<div class="aq-metric"><div class="k">{ui.esc(k)}</div><div class="v" style="font-size:15px">{ui.esc(v)}</div></div>' for k, v in tiles)
    reasons = "".join(f"<li>{ui.esc(r)}</li>" for r in res["reasons"])
    ui.md(f'''<section class="aq-result {kind}"><div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:16px">
        <div><div style="display:flex;align-items:center;gap:8px"><span class="aq-id">{ui.esc(rpt_id(rep))}</span>{ui.status_badge(status)}</div>
        <h3>{ui.esc(title)}</h3><p class="aq-sub" style="font-size:13px">{ui.esc(sub)}</p></div>
        <div class="conf"><div class="k">AI confidence</div><div class="v">{conf}</div></div></div>
        <div class="aq-metrics" style="grid-template-columns:repeat(4,minmax(0,1fr));margin-top:16px">{tile_html}</div>
        <ul class="aq-ul">{reasons}</ul></section>''')
    if res.get("email_request"):
        st.info(
            "Your correction email request is waiting for admin review. "
            "If approved, the report and its PDF will be emailed to "
            f"{config.CORRECTION_DEPARTMENT_EMAIL}."
        )
    c1, c2 = st.columns([1, 2])
    with c1:
        try:
            st.image(str(resolve(rep["photo_path"])), caption=f"{rpt_id(rep)} · rainfall source: {rep['rainfall_source']}", **ui.stretch("image"))
        except Exception:
            pass
    with c2:
        if h and h["level"] in ("High", "Moderate") and h["active"]:
            (st.error if h["level"] == "High" else st.warning)(
                f"{'HIGH FLOOD RISK' if h['level'] == 'High' else 'Flood warning'} at this location. " + " ".join(ADVICE[h["level"]]))
        for n in res["notifications"]:
            st.info(n)
    b1, b2, _ = st.columns([1, 1, 2])
    b1.button("Report another flood", type="primary", **ui.stretch("button"), on_click=_reset)
    b2.button("See on live map", **ui.stretch("button"), on_click=ui.go, args=("Live Flood Map",))


def render():
    _init()
    ss = st.session_state
    h1, h2 = st.columns([3, 1])
    with h1:
        ui.page_header("Report a Flood", "Submit street-level waterlogging in under 60 seconds. AI verifies and maps it immediately.")
    with h2:
        st.markdown(f'<div style="text-align:right">{ui.tag("Anonymous · Under 1 min", "teal", "shield-check")}</div>', unsafe_allow_html=True)
    if ss["rp_result"]:
        _result_view(ss["rp_result"])
        return
    if not get_model_status()["ready"]:
        st.info("The AI model isn't trained yet, so reports are held for manual review by an administrator.")

    # ---------------------------------------------------------------- 1 · photo
    with st.container(key="aq_card_photo"):
        ui.step_head(1, "Upload photograph", "JPG, JPEG, PNG, WEBP")
        left, right = st.columns([7, 5], gap="medium")
        with left:
            photo = st.file_uploader("Flood photograph", type=["jpg", "jpeg", "png", "webp"],
                                     key=f"rp_photo_{ss['rp_n']}", label_visibility="collapsed")
            data = photo.getvalue() if photo else None
            if data:
                st.image(data, **ui.stretch("image"))
                sig = (photo.name, len(data))
                if ss.get("rp_exif_sig") != sig:
                    ss["rp_exif_sig"] = sig
                    gps = extract_gps(data)
                    ss["rp_has_gps"] = bool(gps)
                    if gps:
                        ss["rp_lat"], ss["rp_lon"] = gps
                        ss["rp_loc_note"] = "Location read from the photo's EXIF GPS data."
                st.caption(f"{photo.name} · {'EXIF GPS found — location filled in' if ss.get('rp_has_gps') else 'no GPS data in this photo'}")
            else:
                st.caption("GPS metadata (EXIF) is extracted automatically if the photo has it. On a phone, tap to use the camera.")
        with right:
            tips = ["Include road kerbs, tyres or lamp posts so the AI can gauge depth.",
                    "Keep the camera level and avoid blurry motion shots.",
                    "Take the photo now — old or repeated photos are sent for review."]
            lis = "".join(f'<li>{icon("check", 14, color="#22C55E")}<span>{ui.esc(t)}</span></li>' for t in tips)
            ui.md(f'<div class="aq-tips"><h3>{icon("info", 16, color="#22D3EE")} Photography tips</h3><ul>{lis}</ul></div>')

    # ---------------------------------------------------------------- 2 · location
    with st.container(key="aq_card_loc"):
        l1, l2 = st.columns([3, 1])
        with l1:
            ui.step_head(2, "Identify location")
        with l2:
            use_geo = False
            try:
                from streamlit_js_eval import get_geolocation
                use_geo = st.toggle("Use device GPS", key="rp_use_geo")
            except Exception:
                get_geolocation = None
            if use_geo and get_geolocation:
                loc = get_geolocation()
                if loc and "coords" in loc:
                    pt = (round(loc["coords"]["latitude"], 6), round(loc["coords"]["longitude"], 6))
                    if ss.get("rp_geo_applied") != pt:
                        ss["rp_geo_applied"] = pt
                        ss["rp_lat"], ss["rp_lon"] = pt
                        ss["rp_loc_note"] = "Using your device location."
        mcol, ccol = st.columns([7, 5], gap="medium")
        with mcol:
            out = ui.show_map(_picker(ss["rp_lat"], ss["rp_lon"]), height=300,
                              key=mapkit.stable_key("rp_picker", round(ss["rp_lat"], 5), round(ss["rp_lon"], 5)),
                              returned=["last_clicked"], center=[ss["rp_lat"], ss["rp_lon"]])
            click = (out or {}).get("last_clicked")
            if click:
                pt = (round(click["lat"], 6), round(click["lng"], 6))
                if ss.get("rp_click_applied") != pt:
                    ss["rp_click_applied"] = pt
                    ss["rp_lat"], ss["rp_lon"] = pt
                    ss["rp_loc_note"] = "Pin placed from the map."
                    st.rerun()  # redraw the map so the pin visibly moves to where you tapped
            st.caption("Click the map to move the location pin.")
        with ccol:
            shown = (ss.get("rp_landmark") or "").strip() or fmt_coords(ss["rp_lat"], ss["rp_lon"])
            ui.md(f'<div class="aq-loc">{icon("map-pinned", 20)}<div><div class="k">Selected location</div><div class="v">{ui.esc(shown)}</div></div></div>')
            n1, n2 = st.columns(2)
            n1.number_input("Latitude", min_value=-90.0, max_value=90.0, step=0.0001, format="%.6f", key="rp_lat")
            n2.number_input("Longitude", min_value=-180.0, max_value=180.0, step=0.0001, format="%.6f", key="rp_lon")
            st.text_input("Landmark (optional)", key="rp_landmark", max_chars=config.MAX_LANDMARK_CHARS,
                          placeholder="e.g. Near the main gate")
            st.caption(ss["rp_loc_note"])

    # ---------------------------------------------------------------- 3 · severity
    with st.container(key="aq_card_sev"):
        ui.step_head(3, "Describe severity")
        with st.container(key="aq_sev"):
            severity = st.radio("Severity", list(SEVERITY), format_func=lambda k: SEVERITY[k], key="rp_severity",
                                label_visibility="collapsed", index=1)
        d1, d2 = st.columns(2, gap="medium")
        with d1:
            st.text_area("Optional description", key="rp_desc", max_chars=config.MAX_DESCRIPTION_CHARS, height=90,
                         placeholder="Blocked lane, drainage note, anything that helps responders…")
        with d2:
            r1, r2 = st.columns(2)
            rain_choice = r1.selectbox("Rainfall intensity", [AUTO_RAIN] + list(config.RAIN_PRESETS), key="rp_rain",
                                       help="Automatic mode fetches the last hour's rainfall for your location from Open-Meteo.")
            rain_override = r2.number_input("Manual override (mm/hr)", min_value=0.0, max_value=300.0, step=0.5,
                                            value=None, placeholder="e.g. 8", key="rp_rain_mm")
            st.caption("Bands used for scoring: light < 2.5 · moderate 2.5–7.5 · heavy > 7.5 mm/hr. Offline? Pick a level or type a value.")

        with st.container(key="aq_card_correction"):
            ui.step_head(4, "Optional department correction request")
            request_correction = st.checkbox(
                "Request mail to respective department for correction",
                key="rp_request_correction",
            )
            st.caption(
                "An administrator reviews this request before anything is sent. "
                f"If approved, your report, photo, location and description are emailed to "
                f"{config.CORRECTION_DEPARTMENT_EMAIL}."
            )
            correction_note = ""
            if request_correction:
                correction_note = st.text_area(
                    "What should the department review or correct? (optional)",
                    key="rp_correction_note",
                    max_chars=config.MAX_DESCRIPTION_CHARS,
                    height=90,
                    placeholder="Briefly explain what needs attention…",
                )

        f1, f2 = st.columns([3, 1.3])
        with f1:
            ui.md(f'<div style="display:flex;align-items:center;gap:8px;color:#94A3B8;font-size:13px;padding-top:10px">{icon("lock", 16, color="#14B8A6")}'
                  'Privacy: no name, phone number or email is collected. Location data stays inside this system.</div>')
        with f2:
            submit = st.button("Submit Flood Report", type="primary", **ui.stretch("button"))

    if submit:
        try:
            with st.status("Processing your report…", expanded=True) as status:
                st.write("Checking the photo…")
                res = submit_report(
                    photo_bytes=data, latitude=ss["rp_lat"], longitude=ss["rp_lon"], severity=severity,
                    description=ss.get("rp_desc", ""), landmark=ss.get("rp_landmark", ""), rainfall_choice=rain_choice,
                    rainfall_override_mm=rain_override,
                    request_correction=request_correction,
                    correction_note=correction_note)
                st.write("Updating the map and hotspots…")
                status.update(label="Done", state="complete", expanded=False)
            ss["rp_result"] = res
            st.rerun()
        except ReportError as exc:
            st.error(str(exc))
    ui.disclaimer()
