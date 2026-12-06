"""Shared Leaflet/Folium pieces. Everything here avoids optional CDN plugins and icon fonts: if one of those
fails to load, Leaflet's script stops and the markers silently disappear."""
import hashlib
from urllib.parse import quote

import folium
import config

# Explicit tile URLs (folium's built-in tile *names* are resolved differently between folium versions;
# a miss turns the name into a bogus URL and gives a blank grey map).
BASEMAPS = {
    "Dark Ocean GIS": ("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
                       "&copy; OpenStreetMap contributors &copy; CARTO", "abcd"),
    "Street map": ("https://tile.openstreetmap.org/{z}/{x}/{y}.png", "&copy; OpenStreetMap contributors", "abc"),
    "Light map": ("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
                  "&copy; OpenStreetMap contributors &copy; CARTO", "abcd"),
}


def add_basemaps(fmap, selected="Dark Ocean GIS"):
    if selected not in BASEMAPS:
        selected = "Dark Ocean GIS"
    for name, (url, attr, sub) in BASEMAPS.items():
        # CARTO requires the Basemaps API key as the `key` query parameter.
        # Keep the key in .env; never hard-code it into the source or commit it.
        if "cartocdn.com" in url and config.CARTO_API_KEY:
            url = f"{url}?key={quote(config.CARTO_API_KEY, safe='')}"
        folium.TileLayer(tiles=url, attr=attr, name=name, subdomains=sub, max_zoom=20,
                         show=(name == selected)).add_to(fmap)


def pin_icon(color="#14B8A6", size=34):
    """Pure-CSS map pin (no Font Awesome / glyphicon download needed)."""
    return folium.DivIcon(
        icon_size=(1, 1), icon_anchor=(0, 0), class_name="aq-div",
        html=(f'<div style="position:absolute;left:0;top:0;width:{size}px;height:{size}px;transform:translate(-50%,-100%) rotate(-45deg);'
              f'border-radius:50% 50% 50% 0;background:{color};border:3px solid #F1F7FA;box-shadow:0 2px 8px rgba(0,0,0,.5)">'
              f'<span style="position:absolute;left:50%;top:50%;width:10px;height:10px;margin:-5px 0 0 -5px;border-radius:50%;background:#071827"></span></div>'))


def stable_key(prefix, *parts):
    """A widget key that changes whenever the map's content changes, so streamlit-folium re-mounts the map
    (otherwise it can keep showing a stale view after a click, GPS fix or filter change)."""
    digest = hashlib.md5(repr(parts).encode()).hexdigest()[:10]
    return f"{prefix}_{digest}"
