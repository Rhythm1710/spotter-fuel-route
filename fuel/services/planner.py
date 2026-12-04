"""Turn two places into a route, the stops to buy fuel at, and the cost."""

from __future__ import annotations

import time

from django.conf import settings

from fuel.services.fuel_plan import Station, max_station_gap, plan_fuel
from fuel.services.geo import cumulative_miles, encode_polyline, sample_indices, simplify_lonlat
from fuel.services.geocode import GeocodeError, locate
from fuel.services.osrm import OsrmError, get_route
from fuel.services.stops_index import get_stop_index

METERS_PER_MILE = 1609.344


class TripError(Exception):
    def __init__(self, message: str, status: int = 400, **payload):
        super().__init__(message)
        self.status = status
        self.payload = payload


def _number(name: str, value, default: float, low: float, high: float) -> float:
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise TripError(f"{name} must be a number.") from exc
    if not low <= number <= high:
        raise TripError(f"{name} must be between {low} and {high}.")
    return number


def in_united_states(lat: float, lng: float) -> bool:
    """Rough boxes for the lower 48, Alaska, and Hawaii.

    Place names are also checked against US state codes. The lower-48 box
    includes a little water and a strip of southern Canada; a lat/lng dropped
    on the Canadian side of a border city can pass. City/state text cannot.
    """
    if 24.4 <= lat <= 49.5 and -125.0 <= lng <= -66.5:
        return True
    if 51.0 <= lat <= 71.6 and -170.0 <= lng <= -129.0:
        return True
    if 18.8 <= lat <= 22.5 and -160.6 <= lng <= -154.5:
        return True
    return False


def _location_payload(located: dict) -> dict:
    return {
        "query": located.get("query"),
        "label": located.get("label"),
        "lat": round(float(located["lat"]), 6),
        "lng": round(float(located["lng"]), 6),
        "geocode_source": located.get("geocode_source"),
        "from_cache": bool(located.get("from_cache")),
    }


def plan_trip(payload: dict) -> tuple[int, dict]:
    """Plan a trip. Returns an HTTP status and a JSON-ready body."""
    started = time.perf_counter()
    if not isinstance(payload, dict):
        raise TripError("JSON object expected.")

    range_miles = _number("range_miles", payload.get("range_miles"), settings.FUEL_RANGE_MILES, 50, 1500)
    mpg = _number("mpg", payload.get("mpg"), settings.FUEL_MPG, 1, 50)
    corridor_miles = _number(
        "corridor_miles", payload.get("corridor_miles"), settings.FUEL_CORRIDOR_MILES, 1, 30
    )

    try:
        start, start_load_ms, start_calls = locate(payload.get("start"), "start")
        finish, finish_load_ms, finish_calls = locate(payload.get("finish"), "finish")
    except GeocodeError as exc:
        raise TripError(str(exc), status=exc.status) from exc

    for field, located in (("start", start), ("finish", finish)):
        if not in_united_states(located["lat"], located["lng"]):
            raise TripError(f"{field} is outside the United States.")

    geocode_ms = (time.perf_counter() - started) * 1000.0
    osrm_started = time.perf_counter()
    try:
        # A geocoder call already spent part of the 3-call budget, so do not
        # also retry OSRM. Two Nominatim lookups plus one route is the cap.
        geocode_calls = start_calls + finish_calls
        route, route_cached, osrm_calls = get_route(
            start["lat"],
            start["lng"],
            finish["lat"],
            finish["lng"],
            retry=geocode_calls == 0,
        )
    except OsrmError as exc:
        raise TripError(str(exc), status=502) from exc
    osrm_ms = (time.perf_counter() - osrm_started) * 1000.0

    distance_miles = route["distance_meters"] / METERS_PER_MILE
    coordinates = route["coordinates"]
    cumulative = cumulative_miles(coordinates)
    raw_total = float(cumulative[-1]) if len(cumulative) else 0.0
    scale = distance_miles / raw_total if raw_total > 1e-6 else 1.0

    index_started = time.perf_counter()
    index, index_ms = get_stop_index(settings.STOPS_PATH)
    near = index.along_route(coordinates, cumulative, corridor_miles)
    for stop in near:
        stop["mile_marker"] = float(stop["mile_marker"]) * scale
    corridor_ms = (time.perf_counter() - index_started) * 1000.0

    stations = [
        Station(mile=float(stop["mile_marker"]), price=float(stop["price"]), ref=stop) for stop in near
    ]
    gap = max_station_gap([station.mile for station in stations], distance_miles)

    plan_started = time.perf_counter()
    plan = plan_fuel(stations, distance_miles, range_miles=range_miles, mpg=mpg)
    plan_ms = (time.perf_counter() - plan_started) * 1000.0

    purchases = _purchases(plan)
    # Thin the router line before simplifying it. A national route has tens of
    # thousands of points; the map does not need a vertex every few dozen meters.
    draw_started = time.perf_counter()
    draw_at = sample_indices(cumulative, 0.75)
    draw_coords = [coordinates[index] for index in draw_at]
    geometry = {"type": "LineString", "coordinates": simplify_lonlat(draw_coords, epsilon_deg=0.004)}
    geometry_ms = (time.perf_counter() - draw_started) * 1000.0
    body = {
        "start": _location_payload(start),
        "finish": _location_payload(finish),
        "distance_miles": round(distance_miles, 2),
        "duration_seconds": round(float(route["duration_seconds"]), 1),
        "geometry": geometry,
        "polyline": encode_polyline(geometry["coordinates"]),
        "stops": purchases,
        "total_miles": round(distance_miles, 2),
        "total_gallons": round(sum(item["gallons"] for item in purchases), 3),
        "total_cost": round(sum(item["cost"] for item in purchases), 2),
        "gallons_consumed": round(distance_miles / mpg, 3),
        "gallons_purchased": round(sum(item["gallons"] for item in purchases), 3),
        "initial_gallons": round(range_miles / mpg, 3),
        "stations_near_route": len(near),
        "max_station_gap_miles": round(gap, 2),
        "assumptions": {
            "start_tank": "full",
            "initial_fuel_cost": "not charged; the tank is already full",
            "range_miles": range_miles,
            "mpg": mpg,
            "tank_gallons": round(range_miles / mpg, 3),
            "corridor_miles": corridor_miles,
            "mile_marker": "distance along the route; the short detour off the highway is not added",
            "stop_coordinates": "city/state centroid from the offline dataset, not the pump",
        },
        "external_calls": {
            "osrm": osrm_calls,
            "geocode": start_calls + finish_calls,
            "total": osrm_calls + start_calls + finish_calls,
        },
        "cache": {
            "route": route_cached,
            "start": bool(start.get("from_cache")),
            "finish": bool(finish.get("from_cache")),
        },
        "timings_ms": {
            "index_load": round(index_ms, 2),
            "geocode": round(geocode_ms, 2),
            "city_table_load": round(start_load_ms + finish_load_ms, 2),
            "osrm": round(osrm_ms, 2),
            "corridor": round(corridor_ms, 2),
            "fuel_plan": round(plan_ms, 2),
            "geometry": round(geometry_ms, 2),
            "total": round((time.perf_counter() - started) * 1000.0, 2),
        },
    }
    if not plan.reachable:
        body["error"] = "no_reachable_stop"
        body["message"] = plan.message
        body["farthest_mile"] = round(plan.farthest_mile, 2)
        # Timings were captured before this return; refresh total.
        body["timings_ms"]["total"] = round((time.perf_counter() - started) * 1000.0, 2)
        return 422, body
    body["timings_ms"]["total"] = round((time.perf_counter() - started) * 1000.0, 2)
    return 200, body


def _purchases(plan) -> list[dict]:
    rows = []
    for purchase in plan.purchases:
        stop = purchase.station.ref or {}
        gallons = round(purchase.gallons, 3)
        cost = round(purchase.cost, 2)
        rows.append(
            {
                "opis_id": stop.get("opis_id"),
                "name": stop.get("name"),
                "address": stop.get("address"),
                "city": stop.get("city"),
                "state": stop.get("state"),
                "rack_id": stop.get("rack_id"),
                "lat": stop.get("lat"),
                "lng": stop.get("lng"),
                "price_per_gallon": round(float(purchase.station.price), 4),
                "mile_marker": round(float(purchase.station.mile), 2),
                "miles_from_route": round(float(stop.get("miles_from_route") or 0.0), 2),
                "gallons": gallons,
                "cost": cost,
                "tank_gallons_after": round(purchase.tank_gallons_after, 3),
            }
        )
    return rows
