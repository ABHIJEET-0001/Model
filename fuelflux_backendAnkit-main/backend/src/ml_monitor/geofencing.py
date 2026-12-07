"""Geofencing helpers: distance between two GPS points and radius checks."""
import math

EARTH_RADIUS_M = 6_371_000  # mean Earth radius in metres


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres between two GPS points (pure stdlib, no numpy required)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lon2) - math.radians(lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def destination_point(lat: float, lon: float, distance_m: float, bearing_deg: float) -> tuple[float, float]:
    """Point reached by travelling `distance_m` from (lat, lon) along `bearing_deg`."""
    d = distance_m / EARTH_RADIUS_M
    brg = math.radians(bearing_deg)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(brg))
    l2 = l1 + math.atan2(
        math.sin(brg) * math.sin(d) * math.cos(p1),
        math.cos(d) - math.sin(p1) * math.sin(p2),
    )
    return math.degrees(p2), math.degrees(l2)


def is_inside_geofence(distance_m: float, radius_m: float) -> bool:
    """True if the employee is within the allowed radius."""
    return distance_m <= radius_m
