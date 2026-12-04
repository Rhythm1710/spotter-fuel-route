"""In-memory truck stops and a KD-tree of their coordinates.

Built once per process from data/stops.json. Nothing in here geocodes.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from fuel.services.geo import cumulative_miles, project_onto_segment, sample_indices, to_index_xy

_LOCK = threading.Lock()
_INDEX: StopIndex | None = None
_LOAD_MS = 0.0


class StopIndex:
    def __init__(self, stops: list[dict]):
        cleaned = []
        for stop in stops:
            try:
                lat = float(stop["lat"])
                lng = float(stop["lng"])
                price = float(stop["price"])
            except (KeyError, TypeError, ValueError):
                continue
            if price <= 0 or not (-90 <= lat <= 90 and -180 <= lng <= 180):
                continue
            cleaned.append({**stop, "lat": lat, "lng": lng, "price": price})
        self.stops = cleaned
        if not cleaned:
            self._lat = np.zeros(0)
            self._lng = np.zeros(0)
            self._tree = None
            return
        self._lat = np.array([stop["lat"] for stop in cleaned], dtype=float)
        self._lng = np.array([stop["lng"] for stop in cleaned], dtype=float)
        x, y = to_index_xy(self._lat, self._lng)
        self._tree = cKDTree(np.column_stack([np.asarray(x), np.asarray(y)]))

    @classmethod
    def from_file(cls, path: str | Path) -> StopIndex:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        stops = payload["stops"] if isinstance(payload, dict) else payload
        return cls(stops)

    def along_route(
        self,
        lonlat: list[list[float]],
        cumulative: np.ndarray,
        corridor_miles: float,
        *,
        sample_miles: float = 5.0,
        detail_miles: float = 1.0,
    ) -> list[dict]:
        """Stops within corridor_miles of the polyline, each with a mile marker.

        The router line is thinned to about one point per mile before the
        projection. That keeps mile markers within a mile of the true trace,
        which is far tighter than the tank, and it keeps the search cheap.
        Mile markers are scaled by the caller to the router's distance.
        """
        if self._tree is None or len(lonlat) < 2 or corridor_miles <= 0:
            return []

        if detail_miles > 0 and len(lonlat) > 2:
            kept = sample_indices(cumulative, detail_miles)
            lonlat = [lonlat[index] for index in kept]
            cumulative = np.asarray(cumulative, dtype=float)[kept]

        indices = sample_indices(cumulative, sample_miles)
        sample_lng = np.array([lonlat[index][0] for index in indices], dtype=float)
        sample_lat = np.array([lonlat[index][1] for index in indices], dtype=float)
        sample_x, sample_y = to_index_xy(sample_lat, sample_lng)
        sample_xy = np.column_stack([np.asarray(sample_x), np.asarray(sample_y)])
        # Pad for projection distortion and for stops that sit between samples.
        query_radius = (corridor_miles + sample_miles / 2.0) * 1.35
        neighbours = self._tree.query_ball_point(sample_xy, r=query_radius)

        # Remember which sample was closest in index-space so the precise
        # projection only inspects a short window of the polyline.
        closest_sample: dict[int, tuple[float, int]] = {}
        for sample_number, hits in enumerate(neighbours):
            sample_mile = float(cumulative[indices[sample_number]])
            for stop_index in hits:
                distance = float(
                    np.hypot(sample_xy[sample_number, 0] - self._tree.data[stop_index, 0],
                             sample_xy[sample_number, 1] - self._tree.data[stop_index, 1])
                )
                previous = closest_sample.get(stop_index)
                if previous is None or distance < previous[0]:
                    closest_sample[stop_index] = (distance, sample_number)

        found: list[dict] = []
        miles = cumulative
        for stop_index, (_distance, sample_number) in closest_sample.items():
            anchor = float(miles[indices[sample_number]])
            window = sample_miles + corridor_miles + 1.0
            left = int(np.searchsorted(miles, anchor - window, side="left"))
            right = int(np.searchsorted(miles, anchor + window, side="right"))
            left = max(0, left)
            right = min(len(lonlat) - 1, max(left + 1, right))
            best_distance = None
            best_mile = None
            lat = float(self._lat[stop_index])
            lng = float(self._lng[stop_index])
            for segment in range(left, right):
                fraction, distance = project_onto_segment(
                    lat,
                    lng,
                    float(lonlat[segment][1]),
                    float(lonlat[segment][0]),
                    float(lonlat[segment + 1][1]),
                    float(lonlat[segment + 1][0]),
                )
                if best_distance is None or distance < best_distance:
                    best_distance = distance
                    best_mile = float(miles[segment] + fraction * (miles[segment + 1] - miles[segment]))
            if best_distance is None or best_distance > corridor_miles:
                continue
            stop = self.stops[stop_index]
            found.append({**stop, "mile_marker": best_mile, "miles_from_route": best_distance})
        found.sort(key=lambda stop: (stop["mile_marker"], stop["price"], stop.get("opis_id") or 0))
        return found


def get_stop_index(path: str | Path) -> tuple[StopIndex, float]:
    """Return the process-wide index and how many milliseconds it took to build.

    The load time is 0 after the first call.
    """
    global _INDEX, _LOAD_MS
    if _INDEX is not None:
        return _INDEX, 0.0
    with _LOCK:
        if _INDEX is None:
            import time

            started = time.perf_counter()
            _INDEX = StopIndex.from_file(path)
            _LOAD_MS = (time.perf_counter() - started) * 1000.0
        return _INDEX, _LOAD_MS if _INDEX is not None else 0.0


def set_stop_index(index: StopIndex | None) -> None:
    """Test hook. Pass None to drop the cached index."""
    global _INDEX
    with _LOCK:
        _INDEX = index
