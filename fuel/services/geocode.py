"""Resolve a start or finish to a coordinate.

City/state strings are answered from the bundled offline table. Anything else
is sent to Nominatim once and cached. Stop coordinates are never geocoded here.
"""

from __future__ import annotations

import re
import threading

from django.conf import settings
from django.core.cache import cache

import requests

from fuel.pipeline import US_STATES, load_city_index, lookup_city, parse_place

_LOCK = threading.Lock()
_INDEX = None
_LOAD_MS = 0.0


class GeocodeError(Exception):
    def __init__(self, message: str, *, status: int = 400):
        super().__init__(message)
        self.status = status


def warm_cities() -> float:
    index, load_ms = _city_index()
    return load_ms if index is not None else 0.0


def _city_index():
    global _INDEX, _LOAD_MS
    if _INDEX is not None:
        return _INDEX, 0.0
    with _LOCK:
        if _INDEX is None:
            import time

            started = time.perf_counter()
            _INDEX = load_city_index(settings.CITIES_PATH)
            _LOAD_MS = (time.perf_counter() - started) * 1000.0
        return _INDEX, _LOAD_MS


def set_city_index(index) -> None:
    global _INDEX
    with _LOCK:
        _INDEX = index


def _cache_key(query: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", " ".join(query.strip().lower().split())).strip("-")
    return "geocode-v1-" + slug


_COORD_PAIR = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def _coordinate_pair(text: str) -> tuple[float, float] | None:
    match = _COORD_PAIR.match(text)
    if not match:
        return None
    lat, lng = float(match.group(1)), float(match.group(2))
    if -90 <= lat <= 90 and -180 <= lng <= 180:
        return lat, lng
    return None


def geocode_query(query: str) -> tuple[dict, float]:
    """Return a location dict and milliseconds spent loading the city table."""
    text = " ".join(query.strip().split())
    if not text:
        raise GeocodeError("A place is required.")
    if len(text) > 200:
        raise GeocodeError("Place text is too long.")

    pair = _coordinate_pair(text)
    if pair is not None:
        lat, lng = pair
        return {
            "query": text,
            "label": f"{lat:.5f}, {lng:.5f}",
            "lat": lat,
            "lng": lng,
            "geocode_source": "coordinates",
            "from_cache": False,
        }, 0.0

    cached = cache.get(_cache_key(text))
    if cached is not None:
        return {**cached, "from_cache": True}, 0.0

    index, load_ms = _city_index()
    parsed = parse_place(text)
    if parsed is not None:
        city, state = parsed
        hit = lookup_city(index, city, state)
        if hit is not None:
            lat, lng, display = hit
            if state not in US_STATES:
                raise GeocodeError(f"{display}, {state} is outside the United States.")
            located = {
                "query": text,
                "label": f"{display}, {state}",
                "lat": lat,
                "lng": lng,
                "geocode_source": "offline",
                "from_cache": False,
            }
            cache.set(_cache_key(text), located, timeout=settings.GEOCODE_CACHE_SECONDS)
            return located, load_ms

    located = _nominatim(text)
    cache.set(_cache_key(text), located, timeout=settings.GEOCODE_CACHE_SECONDS)
    return located, load_ms


def _nominatim(query: str) -> dict:
    url = settings.NOMINATIM_BASE_URL.rstrip("/") + "/search"
    try:
        response = requests.get(
            url,
            params={
                "q": query,
                "format": "jsonv2",
                "limit": 1,
                "countrycodes": "us",
                "addressdetails": 1,
            },
            headers={"User-Agent": settings.HTTP_USER_AGENT, "Accept": "application/json"},
            timeout=(5, 15),
        )
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        raise GeocodeError(
            f"Could not geocode '{query}' offline, and the geocoder was unreachable.",
            status=502,
        ) from exc
    except ValueError as exc:
        raise GeocodeError(f"Could not geocode '{query}'.", status=502) from exc
    if not payload:
        raise GeocodeError(f"Could not geocode '{query}' in the United States.")
    hit = payload[0]
    address = hit.get("address") or {}
    country = (address.get("country_code") or "").lower()
    if country and country != "us":
        raise GeocodeError(f"'{query}' is outside the United States.")
    try:
        lat = float(hit["lat"])
        lng = float(hit["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        raise GeocodeError(f"Could not geocode '{query}'.") from exc
    return {
        "query": query,
        "label": hit.get("display_name") or query,
        "lat": lat,
        "lng": lng,
        "geocode_source": "nominatim",
        "from_cache": False,
    }


def locate(value, field_name: str) -> tuple[dict, float, int]:
    """Accept a place string or {lat, lng}. Returns (location, load_ms, http_calls)."""
    if isinstance(value, str):
        located, load_ms = geocode_query(value)
        calls = 1 if located.get("geocode_source") == "nominatim" and not located.get("from_cache") else 0
        return located, load_ms, calls
    if isinstance(value, dict):
        if value.get("lat") is not None and value.get("lng") is not None:
            try:
                lat = float(value["lat"])
                lng = float(value["lng"])
            except (TypeError, ValueError) as exc:
                raise GeocodeError(f"{field_name} lat/lng must be numbers.") from exc
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise GeocodeError(f"{field_name} lat/lng is out of range.")
            query = value.get("query") or value.get("place")
            return {
                "query": query,
                "label": query or f"{lat:.5f}, {lng:.5f}",
                "lat": lat,
                "lng": lng,
                "geocode_source": "coordinates",
                "from_cache": False,
            }, 0.0, 0
        text = value.get("query") or value.get("place")
        if isinstance(text, str):
            return locate(text, field_name)
    raise GeocodeError(
        f"{field_name} must be a place string like 'Chicago, IL' or an object with lat and lng."
    )
