"""One driving-route request to OSRM. The base URL is configurable."""

from __future__ import annotations

from django.conf import settings
from django.core.cache import cache

import requests

_CACHE_PREFIX = "osrm-v1"


class OsrmError(Exception):
    """The router did not return a route."""


def _cache_key(lat1: float, lng1: float, lat2: float, lng2: float) -> str:
    # About 11 meters. Nearby requests share one router call.
    return f"{_CACHE_PREFIX}-{lat1:.4f}-{lng1:.4f}-{lat2:.4f}-{lng2:.4f}"


def fetch_route(lat1: float, lng1: float, lat2: float, lng2: float) -> tuple[dict, int]:
    """Return the parsed route and how many HTTP calls were made (1, or 2 on retry)."""
    base = settings.OSRM_BASE_URL.rstrip("/")
    url = f"{base}/route/v1/driving/{lng1:.6f},{lat1:.6f};{lng2:.6f},{lat2:.6f}"
    params = {"overview": "full", "geometries": "geojson", "steps": "false"}
    headers = {"User-Agent": settings.HTTP_USER_AGENT, "Accept": "application/json"}
    last_error: Exception | None = None
    calls = 0
    for attempt in range(2):
        calls += 1
        try:
            response = requests.get(url, params=params, headers=headers, timeout=(5, 25))
        except requests.RequestException as exc:
            last_error = exc
            if attempt == 0:
                continue
            raise OsrmError(f"Routing service could not be reached: {exc}") from exc
        if response.status_code >= 500 and attempt == 0:
            last_error = OsrmError(f"Routing service returned HTTP {response.status_code}")
            continue
        if response.status_code >= 400:
            raise OsrmError(f"Routing service returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise OsrmError("Routing service returned invalid JSON") from exc
        if payload.get("code") != "Ok" or not payload.get("routes"):
            message = payload.get("message") or payload.get("code") or "no route"
            raise OsrmError(f"No driving route: {message}")
        route = payload["routes"][0]
        geometry = route.get("geometry") or {}
        coordinates = geometry.get("coordinates") or []
        if len(coordinates) < 2:
            raise OsrmError("Routing service returned an empty geometry")
        return {
            "distance_meters": float(route["distance"]),
            "duration_seconds": float(route.get("duration") or 0.0),
            "coordinates": coordinates,
        }, calls
    raise OsrmError(str(last_error or "Routing service failed"))


def get_route(lat1: float, lng1: float, lat2: float, lng2: float) -> tuple[dict, bool, int]:
    """Cached route. Returns (route, cache_hit, http_calls)."""
    key = _cache_key(lat1, lng1, lat2, lng2)
    cached = cache.get(key)
    if cached is not None:
        return cached, True, 0
    route, calls = fetch_route(lat1, lng1, lat2, lng2)
    cache.set(key, route, timeout=settings.ROUTE_CACHE_SECONDS)
    return route, False, calls
