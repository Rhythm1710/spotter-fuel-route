"""Distances and polyline helpers. No network access."""

from __future__ import annotations

import math

import numpy as np

EARTH_RADIUS_MILES = 3958.7613
MILES_PER_DEG_LAT = 69.172
# Single reference latitude for the KD-tree. Queries are padded and then
# rechecked with a local projection, so the tree only has to be close.
_INDEX_LAT = 39.0
_INDEX_COS = math.cos(math.radians(_INDEX_LAT))


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1_r, lat2_r = math.radians(lat1), math.radians(lat2)
    dlat = lat2_r - lat1_r
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def to_index_xy(lat: np.ndarray | float, lng: np.ndarray | float):
    """Equirectangular miles used only by the spatial index."""
    return lng * _INDEX_COS * MILES_PER_DEG_LAT, lat * MILES_PER_DEG_LAT


def cumulative_miles(lonlat: list[list[float]]) -> np.ndarray:
    """Miles along a [lon, lat] polyline, starting at 0."""
    count = len(lonlat)
    if count == 0:
        return np.zeros(0, dtype=float)
    if count == 1:
        return np.zeros(1, dtype=float)
    coords = np.asarray(lonlat, dtype=float)
    lon = np.radians(coords[:, 0])
    lat = np.radians(coords[:, 1])
    dlat = np.diff(lat)
    dlon = np.diff(lon)
    a = np.sin(dlat / 2) ** 2 + np.cos(lat[:-1]) * np.cos(lat[1:]) * np.sin(dlon / 2) ** 2
    steps = 2 * EARTH_RADIUS_MILES * np.arcsin(np.minimum(1.0, np.sqrt(np.clip(a, 0.0, 1.0))))
    cumulative = np.empty(count, dtype=float)
    cumulative[0] = 0.0
    np.cumsum(steps, out=cumulative[1:])
    return cumulative


def sample_indices(cumulative: np.ndarray, spacing_miles: float) -> list[int]:
    count = len(cumulative)
    if count == 0:
        return []
    if spacing_miles <= 0:
        return list(range(count))
    chosen = [0]
    target = float(spacing_miles)
    for index, mile in enumerate(cumulative):
        if mile >= target:
            chosen.append(index)
            target = float(mile) + spacing_miles
    if chosen[-1] != count - 1:
        chosen.append(count - 1)
    return chosen


def project_onto_segment(
    lat: float,
    lon: float,
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> tuple[float, float]:
    """Return (fraction 0..1, distance in miles) from a point to a short segment."""
    cos_lat = math.cos(math.radians((lat1 + lat2) / 2.0))

    def xy(latitude: float, longitude: float) -> tuple[float, float]:
        return longitude * cos_lat * MILES_PER_DEG_LAT, latitude * MILES_PER_DEG_LAT

    ax, ay = xy(lat1, lon1)
    bx, by = xy(lat2, lon2)
    px, py = xy(lat, lon)
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq <= 1e-12:
        fraction = 0.0
    else:
        fraction = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    closest_x = ax + fraction * dx
    closest_y = ay + fraction * dy
    return fraction, math.hypot(px - closest_x, py - closest_y)


def _perpendicular_degrees(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> float:
    x, y = point
    x1, y1 = start
    x2, y2 = end
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq <= 1e-18:
        return math.hypot(x - x1, y - y1)
    fraction = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length_sq))
    return math.hypot(x - (x1 + fraction * dx), y - (y1 + fraction * dy))


def simplify_lonlat(coords: list[list[float]], epsilon_deg: float = 0.002) -> list[list[float]]:
    """Douglas-Peucker. Coordinates are [lon, lat]."""
    count = len(coords)
    if count < 3 or epsilon_deg <= 0:
        return [list(point) for point in coords]
    keep = [False] * count
    keep[0] = True
    keep[-1] = True
    stack = [(0, count - 1)]
    points = [(float(point[0]), float(point[1])) for point in coords]
    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        farthest = -1.0
        farthest_at = None
        for index in range(start + 1, end):
            distance = _perpendicular_degrees(points[index], points[start], points[end])
            if distance > farthest:
                farthest = distance
                farthest_at = index
        if farthest_at is not None and farthest > epsilon_deg:
            keep[farthest_at] = True
            stack.append((start, farthest_at))
            stack.append((farthest_at, end))
    return [list(coords[index]) for index, needed in enumerate(keep) if needed]


def encode_polyline(lonlat: list[list[float]], precision: int = 5) -> str:
    """Google-encoded polyline. Input is [lon, lat], the same order GeoJSON uses."""
    factor = 10**precision
    output: list[str] = []
    previous_lat = 0
    previous_lng = 0
    for point in lonlat:
        latitude = int(round(float(point[1]) * factor))
        longitude = int(round(float(point[0]) * factor))
        output.append(_encode_signed(latitude - previous_lat))
        output.append(_encode_signed(longitude - previous_lng))
        previous_lat = latitude
        previous_lng = longitude
    return "".join(output)


def _encode_signed(value: int) -> str:
    value = ~(value << 1) if value < 0 else (value << 1)
    chunks: list[str] = []
    while value >= 0x20:
        chunks.append(chr((0x20 | (value & 0x1F)) + 63))
        value >>= 5
    chunks.append(chr(value + 63))
    return "".join(chunks)
