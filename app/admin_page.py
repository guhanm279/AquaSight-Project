import hmac
import time

import pandas as pd
import streamlit as st

import config
from ai_model.classifier import get_model_status
from app import ui
from app.icons import icon
from database import create_database as db
from utils import demo_utils, image_utils
from utils.alert_utils import dispatch_notifications, get_active_alerts, send_telegram_alert, telegram_configured
from utils.format_utils import rpt_id
from utils.hotspot_utils import refresh_hotspots_and_scores
from utils.location_utils import fmt_coords, haversine_distance_m
from utils.time_utils import fmt_clock, time_ago
from utils.weather_utils import rain_text
from utils import demo_utils, image_utils
from utils import pdf_service
from utils.email_service import (
    send_authority_email,
    EmailError
)
from utils.time_utils import now_utc, to_iso

MAX_FAILS, LOCK_SECONDS, PAGE = 5, 60, 8


# ------------------------------------------------------------------ auth
def _login():
    ss = st.session_state
    if ss.get("admin_ok"):
        return True
    ui.md(f'<div class="aq-login"><div class="aq-brand" style="justify-content:center;border:0;margin:0 0 4px;height:auto"><div class="mark">{icon("lock", 20)}</div></div>'
          '<h2>Operator sign-in</h2><p>Administrators review citizen reports and manage alerts.</p></div>')
    if not config.admin_credentials_configured():
        st.error("Admin sign-in is disabled until ADMIN_USERNAME and a non-default ADMIN_PASSWORD are configured.")
        return False
    locked = ss.get("admin_lock_until", 0) - time.time()
    if locked > 0:
        st.error(f"Too many failed attempts. Try again in {int(locked)} s.")
        return False
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid, st.form("admin_login"):
        user = st.text_input("Username")
        pwd = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", type="primary", **ui.stretch("button")):
            u, p = config.admin_credentials()
            if hmac.compare_digest(user.encode(), u.encode()) & hmac.compare_digest(pwd.encode(), p.encode()):
                ss["admin_ok"], ss["admin_fails"], ss["admin_user"] = True, 0, u
                st.rerun()
            ss["admin_fails"] = ss.get("admin_fails", 0) + 1
            if ss["admin_fails"] >= MAX_FAILS:
                ss["admin_lock_until"], ss["admin_fails"] = time.time() + LOCK_SECONDS, 0
            st.error("Incorrect username or password.")
    return False


def _after_change(msg):
    hotspots = refresh_hotspots_and_scores()
    note = dispatch_notifications(get_active_alerts(hotspots))
    st.session_state["admin_flash"] = msg + ("  " + " ".join(note) if note else "")
    st.rerun()


# ------------------------------------------------------------------ review queue
def _tile(k, v):
    return f'<div class="aq-metric"><div class="k">{ui.esc(k)}</div><div class="v" style="font-size:14px">{v}</div></div>'


def _report_card(r, verified):
    rid = r["report_id"]
    with st.container(key=f"aq_card_rep{rid}"):
        where = r.get("landmark") or fmt_coords(r["latitude"], r["longitude"])
        ui.md(f'<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:10px"><div>'
              f'<span class="aq-id">{ui.esc(rpt_id(r))}</span><div style="font:600 18px/24px var(--f-head);margin-top:2px">{ui.esc(where)}</div>'
              f'<div class="aq-time">{ui.esc(time_ago(r["timestamp"]))} · {ui.esc(fmt_coords(r["latitude"], r["longitude"]))}</div></div>'
              f'{ui.status_badge(r["report_status"])}</div>')
        p = image_utils.resolve(r["photo_path"])
        if p.is_file():
            st.image(str(p), **ui.stretch("image"))
        else:
            ui.md(ui.empty_html("image", "Photo file missing", "The image was removed from disk."))
        conf = f'{r["ai_confidence"]:.0%}' if r.get("ai_confidence") is not None else "—"
        pred = f'{ui.esc(r.get("ai_prediction") or "—")} ({conf})'
        ui.md('<div class="aq-metrics" style="grid-template-columns:repeat(3,minmax(0,1fr));margin:12px 0">' +
              _tile("AI prediction", pred) + _tile("Severity", ui.sev_badge(r["severity"])) +
              _tile("Rainfall", ui.esc(rain_text(r.get("rainfall_mm")))) + '</div>')
        if r.get("description"):
            ui.md(f'<div class="aq-tile" style="margin-bottom:8px"><div class="k">Citizen description</div><p>{ui.esc(r["description"])}</p></div>')
        if r.get("review_note"):
            ui.md(f'<div class="aq-time" style="margin-bottom:10px">Why: {ui.esc(r["review_note"])}</div>')
        b = st.columns(2)
        if b[0].button("Approve Report", key=f"ap{rid}", type="primary", disabled=r["report_status"] == "Verified", **ui.stretch("button")):
            db.update_report_status(rid, "Verified", note="Approved by admin.")
            _after_change(f"{rpt_id(r)} approved and added to the map.")
        if b[1].button("Reject Report", key=f"danger_rj{rid}", disabled=r["report_status"] == "Rejected", **ui.stretch("button")):
            db.update_report_status(rid, "Rejected", note="Rejected by admin.")
            _after_change(f"{rpt_id(r)} rejected and removed from the public map.")
        with st.expander("More actions"):
            near = sorted((v for v in verified if v["report_id"] != rid),
                          key=lambda v: haversine_distance_m(r["latitude"], r["longitude"], v["latitude"], v["longitude"]))[:10]
            if near:
                by_id = {v["report_id"]: v for v in near}
                tgt = st.selectbox("Duplicate of", list(by_id), key=f"dt{rid}", format_func=lambda i: (
                    f"{rpt_id(by_id[i])} · {int(haversine_distance_m(r['latitude'], r['longitude'], by_id[i]['latitude'], by_id[i]['longitude']))} m · "
                    f"{by_id[i]['severity']} · {time_ago(by_id[i]['timestamp'])}"))
                if st.button("Mark Duplicate", key=f"du{rid}", **ui.stretch("button")):
                    db.update_report_status(rid, "Duplicate", note=f"Duplicate of {rpt_id(by_id[tgt])} (admin).", duplicate_of=tgt)
                    _after_change(f"{rpt_id(r)} merged into the hotspot of {rpt_id(by_id[tgt])}.")
            else:
                st.caption("No verified reports nearby to merge into.")
            rain = st.selectbox("Set rainfall", list(config.RAIN_PRESETS), key=f"rn{rid}")
            if st.button("Apply Rainfall", key=f"ra{rid}", **ui.stretch("button")):
                db.set_rainfall(rid, config.RAIN_PRESETS[rain], "manual")
                _after_change(f"Rainfall for {rpt_id(r)} set to {rain.lower()}.")
            sure = st.checkbox("I'm sure — delete permanently", key=f"sr{rid}")
            if st.button("Delete Report", key=f"danger_de{rid}", disabled=not sure, **ui.stretch("button")):
                image_utils.remove_photo(db.delete_report(rid))
                _after_change(f"{rpt_id(r)} deleted.")


def _queue(counts):
    options = ["Needs Review", "Verified", "Rejected", "Duplicate", "All"]
    total = sum(counts.values())
    choice = st.radio("Show", options, horizontal=True, key="admin_filter",
                      format_func=lambda s: f"{s} ({total if s == 'All' else counts.get(s, 0)})")
    reports = db.fetch_reports() if choice == "All" else db.fetch_reports(status=choice)
    if not reports:
        ui.empty_state("check-circle", "Nothing here", "The queue for this filter is empty.")
        return
    verified = db.fetch_reports(status="Verified")
    limit = st.session_state.get("admin_limit", PAGE)
    shown = reports[:limit]
    for i in range(0, len(shown), 2):
        cols = st.columns(2, gap="medium")
        for col, r in zip(cols, shown[i:i + 2]):
            with col:
                _report_card(r, verified)
    if len(reports) > limit and st.button(f"Show more ({len(reports) - limit} left)"):
        st.session_state["admin_limit"] = limit + PAGE
        st.rerun()


# ------------------------------------------------------------------ all reports
def _all_table():
    rows = db.fetch_reports()
    if not rows:
        ui.empty_state("file-text", "No reports yet", "Submitted reports are listed here.")
        return
    f1, f2 = st.columns([2, 1])
    q = f1.text_input("Filter by ID or location", placeholder="Filter by ID or location…", label_visibility="collapsed").strip().lower()
    status = f2.selectbox("Status", ["All statuses", "Verified", "Needs Review", "Rejected", "Duplicate"], label_visibility="collapsed")
    data = []
    for r in rows:
        data.append({"Report ID": rpt_id(r), "Location": r.get("landmark") or fmt_coords(r["latitude"], r["longitude"]),
                     "Severity": r["severity"].upper(), "AI prediction": (f'{r["ai_prediction"]} ({r["ai_confidence"]:.0%})'
                                                                       if r.get("ai_prediction") and r.get("ai_confidence") is not None else "—"),
                     "Status": r["report_status"], "Rainfall (mm/hr)": r.get("rainfall_mm"),
                     "Hazard score": r.get("hazard_score"), "Timestamp": f'{fmt_clock(r["timestamp"])} · {time_ago(r["timestamp"])}',
                     "Latitude": r["latitude"], "Longitude": r["longitude"]})
    df = pd.DataFrame(data)
    if q:
        mask = df["Report ID"].str.lower().str.contains(q, regex=False) | df["Location"].str.lower().str.contains(q, regex=False)
        df = df[mask]
    if status != "All statuses":
        df = df[df["Status"] == status]
    st.dataframe(df, hide_index=True, height=440, **ui.stretch("dataframe"))
    st.download_button("Download CSV", df.to_csv(index=False).encode(), "aquasight_reports.csv", "text/csv")


# ------------------------------------------------------------------ operations
def _ops():
    m = get_model_status()
    met = m["metrics"]
    fmt = lambda k: f"{met[k]:.1%}" if met.get(k) is not None else "— (Awaiting)"  # noqa: E731
    tiles = "".join(_tile(label, ui.esc(fmt(k))) for label, k in [("Model accuracy", "accuracy"), ("Precision", "precision"), ("Recall", "recall"),
                                                                  ("F1 score", "f1"), ("False-alert rate", "false_alert_rate")])
    tiles += _tile("Test image count", ui.esc(str(met["test_images"])) if met.get("test_images") else "— (N/A)")
    badge = ui.badge("MODEL: OPERATIONAL", "low") if m["ready"] else ui.badge("NO MODEL TRAINED", "mod")
    desc = ("Measured on held-out test images the model never saw. Design target: ≥ 80% on accuracy, precision, recall and F1."
            if m["ready"] else "Train a model to populate these metrics: python ai_model/train_lite.py (CPU, about a minute) or python ai_model/train_model.py (MobileNetV2).")
    st.markdown(ui.card("AI model evaluation metrics", f'<div class="aq-metrics">{tiles}</div>', desc,
                        f'<div style="display:flex;gap:8px;align-items:center">{badge}</div>'), unsafe_allow_html=True)

    c1, c2 = st.columns(2, gap="medium")
    with c1, st.container(key="aq_card_tg"):
        status = '<span style="color:#22D3EE">Connected</span>' if telegram_configured() else '<span style="color:#94A3B8">Not configured</span>'
        ui.md(f'<h2 style="font:600 18px/24px var(--f-head)">Telegram integration</h2><p class="aq-sub" style="font-size:13px">Status: {status}</p>')
        if telegram_configured():
            if st.button("Test Telegram Notification", **ui.stretch("button")):
                ok, msg = send_telegram_alert({"label": "TEST"}, text="AquaSight test message — Telegram is connected.")
                (st.success if ok else st.error)(msg)
        else:
            st.caption("Optional. Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to `.env`, then restart the app.")
        log = db.recent_alert_log(6)
        if log:
            st.dataframe([{"When": fmt_clock(x["sent_at"]), "Hotspot": f'H-{x["hotspot_key"]:03d}', "Channel": x["channel"],
                           "OK": bool(x["ok"])} for x in log], hide_index=True, **ui.stretch("dataframe"))
    with c2, st.container(key="aq_card_scn"):
        ui.md('<h2 style="font:600 18px/24px var(--f-head)">Scenario & cluster controls</h2><p class="aq-sub" style="font-size:13px">'
              'Manage demonstration datasets and spatial hotspot clustering.</p>')
        if st.button("Load Demo Scenario", type="primary", **ui.stretch("button"), help="9 sample reports: one high-risk and one moderate hotspot"):
            _after_change(f"Loaded {demo_utils.load_demo_scenario()} demonstration reports.")
        if st.button("Remove Demo Data", key="danger_demo_rm", **ui.stretch("button")):
            demo_utils.clear_demo_data()
            _after_change("Demonstration data removed.")
        if st.button("Recompute Hotspots", **ui.stretch("button")):
            _after_change("Hotspots and hazard scores recomputed.")
        st.caption(f"Grouping rule: verified reports within {config.HOTSPOT_RADIUS_M} m and {config.HOTSPOT_WINDOW_MIN} min. "
                   f"Alerts expire {config.ACTIVE_WINDOW_HOURS:g} h after the newest report.")


def _correction_email_requests():
    pending = db.correction_email_requests()
    if not pending:
        st.info("There are no correction email requests awaiting review.")
        return

    st.markdown("### Citizen correction requests")
    st.caption(
        "Requests are never sent automatically. Verify the linked report, "
        "review the details, then approve and send or reject the request."
    )
    for request in pending:
        report = db.get_report(request["report_id"])
        with st.container(key=f"aq_correction_request_{request['email_id']}"):
            ui.md(
                f'<div class="aq-correction-head"><div>'
                f'<span class="aq-id">EMAIL-{request["email_id"]:04d}</span>'
                f'<h3>Report {ui.esc(rpt_id(report) if report else request["report_id"])}</h3>'
                f'<p>{ui.esc(request["recipient"])} · Requested {ui.esc(fmt_clock(request["created_at"]))}</p>'
                f'</div>{ui.status_badge(request["request_status"])}</div>'
            )
            if not report:
                st.error("The linked flood report is missing; this request cannot be sent.")
            else:
                location = report.get("landmark") or fmt_coords(
                    report["latitude"], report["longitude"]
                )
                ui.md(
                    f'<div class="aq-correction-details">'
                    f'<b>{ui.esc(location)}</b>'
                    f'<span>{ui.esc(fmt_coords(report["latitude"], report["longitude"]))}'
                    f' · {ui.esc(fmt_clock(report["timestamp"]))}'
                    f' · {ui.esc(report["severity"])}'
                    f' · Report status: {ui.esc(report["report_status"])}</span>'
                    f'<p>{ui.esc(report.get("description") or "No report description provided.")}</p>'
                    f'</div>'
                )
                if request.get("request_note"):
                    ui.md(
                        f'<div class="aq-correction-note"><b>Requested correction</b>'
                        f'<p>{ui.esc(request["request_note"])}</p></div>'
                    )
                photo = image_utils.resolve(report["photo_path"])
                if photo.is_file():
                    st.image(str(photo), caption="Citizen-submitted evidence", **ui.stretch("image"))
                else:
                    st.error("The report photo is missing. The PDF cannot be sent without it.")
            reviewed = st.checkbox(
                "I reviewed this request and the report evidence.",
                key=f"correction_reviewed_{request['email_id']}",
                disabled=not report,
            )
            approve_col, reject_col = st.columns(2)
            verified = bool(report and report["report_status"] == "Verified")
            if approve_col.button(
                "Approve & send",
                key=f"approve_correction_{request['email_id']}",
                type="primary",
                disabled=not reviewed or not verified,
                **ui.stretch("button"),
            ):
                try:
                    pdf_path = pdf_service.generate_complaint_pdf(report)
                    db.update_correction_request_status(
                        request["email_id"], "Approved"
                    )
                    result = send_authority_email(
                        request["email_id"],
                        attachment_paths=[pdf_path],
                    )
                    st.success(result["message"])
                    st.rerun()
                except (EmailError, FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
                    st.error(f"Correction email was not sent: {exc}")
            if reject_col.button(
                "Reject request",
                key=f"reject_correction_{request['email_id']}",
                disabled=not reviewed,
                **ui.stretch("button"),
            ):
                try:
                    db.update_correction_request_status(
                        request["email_id"], "Rejected"
                    )
                    st.success("Correction email request rejected.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
            if report and not verified:
                st.caption("Approve the linked report in the review queue before sending an email.")


def _authority_emails():
    st.subheader("Authority Email Management")
    st.caption(
        "Review citizen requests and prepare verified flood reports "
        "for administrator-approved delivery."
    )
    _correction_email_requests()
    st.divider()

    # Only verified reports can be forwarded.
    reports = db.fetch_reports(status="Verified")

    if not reports:
        st.info("No verified flood reports available to forward.")
        return

    report_map = {r["report_id"]: r for r in reports}

    st.markdown("### 1. Create an email draft")

    with st.form("authority_email_form"):
        selected_id = st.selectbox(
            "Select verified flood report",
            list(report_map.keys()),
            format_func=lambda rid: (
                f"Report #{rid} - "
                f"{report_map[rid].get('landmark') or 'Unknown location'}"
            )
        )

        recipient = st.text_input(
            "Authority email address",
            placeholder="authority@example.com"
        )

        subject = st.text_input(
            "Email subject",
            value="AquaSight - Verified Flood Report"
        )

        body = st.text_area(
            "Email message",
            value=(
                "Dear Sir/Madam,\n\n"
                "A flood report has been verified by the "
                "AquaSight administrator.\n\n"
                "Please find the attached complaint report "
                "containing the location, incident details "
                "and supporting photograph.\n\n"
                "Kindly inspect the location and take "
                "necessary action.\n\n"
                "Regards,\nAquaSight Team"
            ),
            height=220
        )

        save_draft = st.form_submit_button(
            "Save Email Draft",
            type="primary",
            **ui.stretch("button")
        )

    if save_draft:
        try:
            email_id = db.create_email_draft(
                selected_id,
                recipient,
                subject,
                body,
                to_iso(now_utc())
            )

            st.success(
                f"Email draft #{email_id} saved successfully."
            )

        except Exception as exc:
            st.error(str(exc))

    st.divider()

    # ------------------------------------------------
    # 2. Previously saved drafts
    # ------------------------------------------------

    st.markdown("### 2. Review and send saved emails")

    history = db.recent_email_log(20)

    if not history:
        st.info("No email drafts or sending history available.")
        return

    st.dataframe(
        [
            {
                "Email ID": e["email_id"],
                "Report ID": e["report_id"],
                "Type": "Correction request" if e.get("request_type") == "correction" else "Admin draft",
                "Recipient": e["recipient"],
                "Subject": e["subject"],
                "Review": e.get("request_status", "Not Required"),
                "Status": e["status"],
                "Created": e["created_at"]
            }
            for e in history
        ],
        hide_index=True,
        use_container_width=True
    )

    available = [
        e for e in history
        if e["status"] in ("Draft", "Failed")
        and (
            e.get("request_type") != "correction"
            or e.get("request_status") == "Approved"
        )
    ]

    if not available:
        st.success("There are no pending emails to send.")
        return

    email_map = {e["email_id"]: e for e in available}

    selected_email = st.selectbox(
        "Select an email to send",
        list(email_map.keys()),
        format_func=lambda eid: (
            f"Email #{eid} - "
            f"{email_map[eid]['recipient']} "
            f"({email_map[eid]['status']})"
        )
    )

    confirm = st.checkbox(
        "I have reviewed the recipient, subject and message."
    )

    if st.button(
        "Send Authority Email",
        type="primary",
        disabled=not confirm,
        **ui.stretch("button")
    ):
        try:
            email = db.get_email_draft(selected_email)
            report = db.get_report(email["report_id"])

            if not report or report["report_status"] != "Verified":
                raise EmailError(
                    "Only existing verified reports can be forwarded."
                )

            # Generate complaint PDF automatically.
            pdf_path = pdf_service.generate_complaint_pdf(report)

            # Send using the existing Brevo email service.
            result = send_authority_email(
                selected_email,
                attachment_paths=[pdf_path]
            )

            st.success(result["message"])

            st.info(
                f"Email #{selected_email} accepted by Brevo."
            )

        except Exception as exc:
            st.error(f"Email sending failed: {exc}")


# ------------------------------------------------------------------ page
def render():
    if not _login():
        return

    h1, h2 = st.columns([3, 1.6])

    with h1:
        ui.page_header(
            "Admin Panel",
            "Verify queued citizen reports, audit all submissions "
            "and manage AI & Telegram operations."
        )

    with h2:
        st.markdown(
            f'<div style="text-align:right;margin-bottom:6px">'
            f'{ui.tag("Authenticated session", "teal", "lock")}</div>',
            unsafe_allow_html=True
        )

        if st.button("Lock / Switch Operator", **ui.stretch("button")):
            st.session_state["admin_ok"] = False
            st.session_state.pop("admin_user", None)
            st.rerun()

    flash = st.session_state.pop("admin_flash", None)

    if flash:
        st.success(flash)

    # Counts must be defined inside render()
    counts = db.count_by_status()

    # Four Admin Panel tabs
    t1, t2, t3, t4 = st.tabs([
        "A. Review queue",
        "B. All reports",
        "C. Operations",
        "D. Authority Emails"
    ])

    with t1:
        _queue(counts)

    with t2:
        _all_table()

    with t3:
        _ops()

    with t4:
        _authority_emails()
