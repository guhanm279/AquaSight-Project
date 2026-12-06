import math

import config

EARTH_RADIUS_METERS = 6_371_000


def haversine_distance_m(lat1, lon1, lat2, lon2):
    """Great-circle distance between two lat/lon points, in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_METERS * math.asin(min(1.0, math.sqrt(a)))


def valid_coordinates(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    return not (lat == 0 and lon == 0)  # the "null island" default of many broken GPS readers


def centroid(points):
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def distance_from_pilot_km(lat, lon):
    return haversine_distance_m(lat, lon, config.DEFAULT_LAT, config.DEFAULT_LON) / 1000.0


def outside_pilot_area(lat, lon):
    return bool(config.PILOT_RADIUS_KM) and distance_from_pilot_km(lat, lon) > config.PILOT_RADIUS_KM


def fmt_coords(lat, lon):
    """Decimal degrees with hemisphere letters: 13.0358° N, 77.5970° E."""
    return f"{abs(lat):.4f}° {'N' if lat >= 0 else 'S'}, {abs(lon):.4f}° {'E' if lon >= 0 else 'W'}"
