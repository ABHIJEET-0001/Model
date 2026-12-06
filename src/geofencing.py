"""Geofencing helpers: distance between two GPS points and radius checks."""
import numpy as np

EARTH_RADIUS_M = 6_371_000  # mean Earth radius in metres


def haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres between two GPS points (works with numpy arrays too)."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dphi = p2 - p1
    dlmb = np.radians(lon2) - np.radians(lon1)
    a = np.sin(dphi / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(a))


def destination_point(lat, lon, distance_m, bearing_deg):
    """Point reached by travelling `distance_m` from (lat, lon) along `bearing_deg`."""
    d = distance_m / EARTH_RADIUS_M
    brg = np.radians(bearing_deg)
    p1, l1 = np.radians(lat), np.radians(lon)
    p2 = np.arcsin(np.sin(p1) * np.cos(d) + np.cos(p1) * np.sin(d) * np.cos(brg))
    l2 = l1 + np.arctan2(np.sin(brg) * np.sin(d) * np.cos(p1),
                         np.cos(d) - np.sin(p1) * np.sin(p2))
    return np.degrees(p2), np.degrees(l2)


def is_inside_geofence(distance_m, radius_m):
    """True if the employee is within the allowed radius.
    GPS accuracy is handled separately by the warning manager."""
    return distance_m <= radius_m
