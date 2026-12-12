"""AquaSight 'Deep Ocean Intelligence' design system for Streamlit.

Tokens (colours, type, radii) come from aquasight_design_system.md and live in theme.css. Risk colours are
semantic only: red/amber/green are used exclusively for flood severity, hazard scores and alerts.
"""
import html
import inspect
from functools import lru_cache
from pathlib import Path

import streamlit as st

import config
from app.icons import icon, mask_url
from utils.format_utils import rpt_id, score_text
from utils.location_utils import fmt_coords
from utils.time_utils import fmt_clock, fmt_local, time_ago
from utils.weather_utils import rain_text

NAV = [  # (page name, icon, url slug)
    ("Overview", "layout-dashboard", "overview"),
    ("Report Flood", "camera", "report"),
    ("Live Flood Map", "map", "map"),
    ("Alerts & Warnings", "alert-triangle", "alerts"),
    ("Admin Panel", "shield-check", "admin"),
]
LEVEL_KIND = {"High": "high", "Moderate": "mod", "Low": "low"}
LEVEL_COLOR = {"High": "#EF4444", "Moderate": "#F59E0B", "Low": "#22C55E", "Review": "#94A3B8"}
LEVEL_LABEL = {"High": "HIGH RISK", "Moderate": "MODERATE", "Low": "LOW"}
SEV_KIND = {"High": "high", "Medium": "mod", "Low": "low"}
STATUS_KIND = {"Verified": "low", "Needs Review": "mod", "Rejected": "high", "Duplicate": "review"}


def esc(value):
    return html.escape("" if value is None else str(value))


def H(s):
    """Collapse an HTML template to a single line (Markdown treats indented lines as code blocks)."""
    return "".join(line.strip() for line in s.strip().splitlines())


def md(s):
    st.markdown(H(s), unsafe_allow_html=True)


# ------------------------------------------------------------------ CSS
@lru_cache(maxsize=1)
def _css():
    base = (Path(__file__).parent / "theme.css").read_text()
    nav = "".join(f'[data-testid="stSidebar"] [data-testid="stRadio"] label:nth-of-type({i}){{--ico:{mask_url(ic)}}}'
                  for i, (_, ic, _) in enumerate(NAV, 1))
    return "".join(line.strip() for line in (base + nav).splitlines())


def inject_css():
    st.markdown(f"<style>{_css()}</style>", unsafe_allow_html=True)


# ------------------------------------------------------------------ small pieces
def tag(text, kind="demo", ico=None):
    return f'<span class="aq-tag {kind}">{icon(ico, 14) if ico else ""}{esc(text)}</span>'


def badge(text, kind):
    return f'<span class="aq-badge {kind}">{esc(text)}</span>'


def level_badge(level):
    return badge(LEVEL_LABEL.get(level, level), LEVEL_KIND.get(level, "review"))


def sev_badge(sev):
    return badge(str(sev).upper(), SEV_KIND.get(sev, "review"))


def status_badge(status):
    return badge(status, STATUS_KIND.get(status, "review"))


def score_chip(score, level):
    return f'<span class="aq-score {LEVEL_KIND.get(level, "low")}">{esc(score_text(score))}</span>'


def demo_tag():
    return tag("DEMO DATA", "demo", "flask")


@st.cache_data(show_spinner=False, max_entries=512)
def _thumb(path, size):
    from utils.image_utils import thumbnail_b64
    return thumbnail_b64(path, size)


def thumb_img(photo_path, width=80, height=56, size=160, cls="aq-thumb", alt="Report photo"):
    b64 = _thumb(photo_path, size)
    if b64:
        return f'<img class="{cls}" style="width:{width}px;height:{height}px" alt="{esc(alt)}" src="data:image/jpeg;base64,{b64}">'
    return f'<div class="{cls} ph" style="width:{width}px;height:{height}px">{icon("image", 20)}</div>'


# ------------------------------------------------------------------ chrome
def brand_html():
    return H(f'<div class="aq-brand"><div class="mark">{icon("brand", 20)}</div><div><div class="n">AquaSight</div>'
             '<div class="t">Flood Intelligence</div></div></div>')


def telegram_updates_link():
    return H(
        f'<a class="aq-telegram-link" href="https://t.me/AquaSightFloodAlertBot" '
        'target="_blank" rel="noopener noreferrer" '
        'aria-label="Receive city flood updates on Telegram (opens in a new tab)">'
        f'<span class="aq-telegram-mark">{icon("telegram", 18)}</span>'
        '<span class="aq-telegram-copy"><b>City flood updates</b>'
        '<small>Receive alerts on Telegram</small></span>'
        f'<span class="aq-telegram-open">{icon("external-link", 14)}</span></a>'
    )


def topbar(alert_count):
    md(f'''<div class="aq-topbar"><div class="aq-chip-area">{icon("radar", 16, color="#22D3EE")}
        <span>Pilot area: {esc(config.PILOT_NAME)}</span></div>
        <div class="aq-top-r"><span class="aq-clock hide-sm">{icon("clock", 14)} Updated {esc(fmt_clock())}</span>
        <span class="aq-bell" title="{alert_count} active alert(s)">{icon("bell", 16)}{f'<span class="n">{alert_count}</span>' if alert_count else ""}</span></div></div>''')


def page_header(title, subtitle, right_html=""):
    md(f'<div class="aq-pagehead"><div><h1 class="aq-h1">{esc(title)}</h1><p class="aq-sub">{esc(subtitle)}</p></div>'
       f'<div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">{right_html}</div></div>')


def section_title(text, ico, color):
    md(f'<div class="aq-sec">{icon(ico, 20, color=color)}<span>{esc(text)}</span></div>')


def card(title, body, desc="", right=""):
    d = f'<p class="d">{esc(desc)}</p>' if desc else ""
    return H(f'<section class="aq-card"><div class="hd"><div><h2>{esc(title)}</h2>{d}</div>{right}</div>{body}</section>')


def empty_html(ico, title, text):
    return H(f'<div class="aq-empty">{icon(ico, 28)}<b>{esc(title)}</b><span>{esc(text)}</span></div>')


def empty_state(ico, title, text):
    md(empty_html(ico, title, text))


def kpi(label, value, sub="", ico="file-text", ico_color="#22D3EE", sub_color=None, unit=""):
    sc = f' style="color:{sub_color}"' if sub_color else ""
    u = f' <small>{esc(unit)}</small>' if unit else ""
    md(f'<article class="aq-kpi"><div class="t"><span>{esc(label)}</span>{icon(ico, 16, color=ico_color)}</div>'
       f'<div><div class="v">{esc(value)}{u}</div><div class="s"{sc}>{esc(sub)}</div></div></article>')


# ------------------------------------------------------------------ alert pieces
def status_banner(alerts):
    """Top-of-page risk status, from the live alerts. Always shows an icon + text label, never colour alone."""
    if not alerts:
        md(f'<div class="aq-banner low"><div class="l"><div class="ib">{icon("check-circle", 20)}</div><div>'
           f'<div class="top"><span class="tg">NO ACTIVE ALERTS</span></div>'
           f'<p>No hotspot has crossed a warning threshold in {esc(config.PILOT_NAME)}. Keep reporting waterlogging when you see it.</p></div></div></div>')
        return
    worst = alerts[0]
    high = [a for a in alerts if a["level"] == "High"]
    kind = "high" if high else "mod"
    names = ", ".join(esc(a.get("landmark") or a["label"]) for a in (high or alerts)[:3])
    n = len(high) or len(alerts)
    what = "high-risk waterlogging hotspot" if high else "moderate waterlogging hotspot"
    tg = "HIGH FLOOD RISK DETECTED" if high else "FLOOD WARNING"
    md(f'''<div class="aq-banner {kind}"><div class="l"><div class="ib">{icon("alert-octagon" if high else "alert-triangle", 20)}</div><div>
        <div class="top"><span class="tg">{tg}</span><span class="aq-mono mono">Rainfall: {esc(rain_text(worst["rainfall_mm"]))} · Hazard {esc(score_text(worst["hazard_score"]))} · Updated {esc(time_ago(worst["last_timestamp"]))}</span></div>
        <p>{n} active {what}{"s" if n != 1 else ""} detected: {names}.</p></div></div></div>''')


def hotspot_card(h):
    k = LEVEL_KIND[h["level"]]
    name = h.get("landmark") or h["label"]
    return H(f'''<article class="aq-hot {k}"><div class="row"><div>{level_badge(h["level"])}
        <h3>{esc(name)}</h3><p class="sub">{esc(h["label"])} · {h["report_count"]} verified report{"s" if h["report_count"] != 1 else ""}</p></div>
        {score_chip(h["hazard_score"], h["level"])}</div>
        <div><div class="aq-barlbl"><span>Hazard score</span><b>{esc(rain_text(h["rainfall_mm"]))}</b></div>
        <div class="aq-bar"><span class="{k}" style="width:{min(100, h["hazard_score"] * 10):.0f}%"></span></div></div></article>''')


def alert_card(a, telegram_sent=False):
    from utils.alert_utils import ADVICE
    k = LEVEL_KIND[a["level"]]
    name = a.get("landmark") or a["label"]
    photos = "".join(thumb_img(r["photo_path"], 72, 52, 140, cls="", alt="Supporting report photo") for r in a["reports"][:3])
    tg = f'<span class="aq-badge cyan">{icon("send", 12)} Sent to Telegram</span>' if telegram_sent else ""
    dup = f" · {a['duplicate_count']} duplicate(s) merged" if a.get("duplicate_count") else ""
    label = "HIGH RISK ALERT" if a["level"] == "High" else "MODERATE WARNING"
    return H(f'''<article class="aq-alert {k}"><div class="row" style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start">
        <div>{badge(label, k)} {tg}<h3>{esc(name)}</h3>
        <p class="meta">Updated {esc(time_ago(a["last_timestamp"]))} · {a["report_count"]} verified report{"s" if a["report_count"] != 1 else ""}{esc(dup)} · Peak: {esc(a["highest_severity"].upper())}</p></div>
        {score_chip(a["hazard_score"], a["level"])}</div>
        <div style="margin-top:14px"><div class="aq-barlbl"><span>Hazard score progress</span><b>Rainfall: {esc(rain_text(a["rainfall_mm"]))}</b></div>
        <div class="aq-bar"><span class="{k}" style="width:{min(100, a["hazard_score"] * 10):.0f}%"></span></div></div>
        <div class="aq-tiles"><div class="aq-tile"><div class="k">Trigger reason</div><p>{esc(a["trigger"])}.</p></div>
        <div class="aq-tile act {k if a["level"] == "Moderate" else ""}"><div class="k">Recommended public action</div><p>{esc(" ".join(ADVICE[a["level"]]))}</p></div></div>
        <div class="aq-photos">{photos}</div></article>''')


def report_row(r):
    where = r.get("landmark") or fmt_coords(r["latitude"], r["longitude"])
    ai = ""
    if r.get("ai_confidence") is not None and r.get("ai_backend") not in (None, "none", "demo-seed"):
        ai = f'AI: {esc(r.get("ai_prediction"))} ({r["ai_confidence"]:.0%} confidence)'
    elif r.get("ai_backend") == "demo-seed":
        ai = f'AI: {esc(r.get("ai_prediction"))} ({r["ai_confidence"]:.0%}) · demonstration sample'
    else:
        ai = "AI: not scored"
    rain = rain_text(r.get("rainfall_mm")) if r.get("rainfall_mm") is not None else "rainfall —"
    return H(f'''<article><div class="aq-row-l">{thumb_img(r["photo_path"])}<div class="b">
        <div style="display:flex;align-items:center;gap:8px"><span class="aq-id">{esc(rpt_id(r))}</span>{sev_badge(r["severity"])}</div>
        <h3>{esc(where)}</h3><p>{ai} · {esc(rain)}</p></div></div>
        <div class="aq-row-r">{status_badge(r["report_status"])}<span class="aq-time">{esc(time_ago(r["timestamp"]))}</span></div></article>''')


def reports_card(title, rows, desc="", right=""):
    body = f'<div class="aq-rows">{"".join(report_row(r) for r in rows)}</div>' if rows else \
        empty_html("camera", "No reports yet", "Reports appear here as soon as they are submitted.")
    return card(title, body, desc, right)


# ------------------------------------------------------------------ helpers
def stretch(kind):
    """Full-width kwargs for old and new Streamlit (use_container_width was replaced by width="stretch")."""
    try:
        params = inspect.signature(getattr(st, kind)).parameters
    except (TypeError, ValueError, AttributeError):
        params = {}
    return {"use_container_width": True} if "use_container_width" in params or not params else {"width": "stretch"}


def live(seconds):
    """Auto-refresh a block every N seconds (Streamlit >= 1.37); a plain function on older versions."""
    def deco(fn):
        frag = getattr(st, "fragment", None)
        return frag(run_every=seconds)(fn) if frag else fn
    return deco


def go(page):
    st.session_state["nav"] = page


def show_map(fmap, height=520, key="map", returned=None, center=None):
    """st_folium wrapper that degrades gracefully across streamlit-folium versions."""
    from streamlit_folium import st_folium
    kwargs = dict(height=height, key=key, returned_objects=returned if returned is not None else [])
    if center is not None:
        kwargs["center"] = center
    for extra in ({"use_container_width": True}, {"width": 1100}, {}):
        try:
            return st_folium(fmap, **kwargs, **extra)
        except TypeError:
            continue
    kwargs.pop("center", None)
    return st_folium(fmap, height=height, key=key, returned_objects=kwargs["returned_objects"])


def disclaimer():
    st.caption("AquaSight is a prototype that relies on citizen reports and an AI classifier. "
               "It is not an official warning system — follow guidance from local authorities.")


def step_head(n, title, hint=""):
    h = f'<span class="r">{esc(hint)}</span>' if hint else ""
    md(f'<div class="aq-stephead"><div class="l"><span class="n">{n}</span><h2>{esc(title)}</h2></div>{h}</div>')
