import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from fuel.services.geo import MILES_PER_DEG_LAT, encode_polyline
from fuel.services.stops_index import StopIndex, set_stop_index

LOC_MEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "fuel-route-tests",
    }
}


def _line(start_lat, miles, lng=-98.0, step=8.0):
    coords = []
    mile = 0.0
    while mile < miles - 1e-6:
        coords.append([lng, start_lat + mile / MILES_PER_DEG_LAT])
        mile += step
    coords.append([lng, start_lat + miles / MILES_PER_DEG_LAT])
    return coords


def _stop(opis, mile, price, start_lat=35.0, lng=-98.0):
    return {
        "opis_id": opis,
        "name": f"Stop {opis}",
        "address": "I-35",
        "city": "Testville",
        "state": "KS",
        "rack_id": "9",
        "price": price,
        "lat": start_lat + mile / MILES_PER_DEG_LAT,
        "lng": lng,
    }


def _route(miles, start_lat=35.0):
    return {
        "distance_meters": miles * 1609.344,
        "duration_seconds": miles * 60,
        "coordinates": _line(start_lat, miles),
    }


@override_settings(CACHES=LOC_MEM)
class ApiTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        set_stop_index(
            StopIndex(
                [
                    _stop(1, 200, 5.0),
                    _stop(2, 450, 3.0),
                ]
            )
        )

    def tearDown(self):
        set_stop_index(None)
        cache.clear()

    def test_polyline_matches_the_known_vector(self):
        # (38.5, -120.2) is the canonical Google polyline example.
        self.assertEqual(encode_polyline([[-120.2, 38.5]]), "_p~iF~ps|U")

    @patch("fuel.services.osrm.fetch_route")
    def test_route_buys_at_the_cheaper_stop(self, fetch_route):
        fetch_route.return_value = (_route(600), 1)
        response = self.client.post(
            "/api/route/",
            data=json.dumps({"start": {"lat": 35.0, "lng": -98.0}, "finish": {"lat": 43.7, "lng": -98.0}}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(len(body["stops"]), 1)
        self.assertEqual(body["stops"][0]["opis_id"], 2)
        self.assertAlmostEqual(body["stops"][0]["price_per_gallon"], 3.0, places=2)
        self.assertAlmostEqual(body["total_cost"], 30.0, delta=1.5)
        self.assertEqual(body["external_calls"]["osrm"], 1)
        self.assertEqual(body["external_calls"]["geocode"], 0)
        self.assertEqual(body["geometry"]["type"], "LineString")
        self.assertGreater(len(body["polyline"]), 10)
        self.assertIn("X-Route-Time-Ms", response)
        self.assertFalse(body["cache"]["route"])

    @patch("fuel.services.osrm.fetch_route")
    def test_second_request_reuses_the_cached_route(self, fetch_route):
        fetch_route.return_value = (_route(600), 1)
        payload = json.dumps({"start": {"lat": 35.0, "lng": -98.0}, "finish": {"lat": 43.7, "lng": -98.0}})
        first = self.client.post("/api/route/", data=payload, content_type="application/json")
        second = self.client.post("/api/route/", data=payload, content_type="application/json")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(fetch_route.call_count, 1)
        self.assertTrue(second.json()["cache"]["route"])
        self.assertEqual(second.json()["external_calls"]["total"], 0)

    @patch("fuel.services.osrm.fetch_route")
    def test_short_trip_costs_nothing(self, fetch_route):
        # A stop sits on the route, and the starting tank still covers the trip.
        set_stop_index(StopIndex([_stop(7, 40, 9.0)]))
        fetch_route.return_value = (_route(80), 1)
        response = self.client.post(
            "/api/route/",
            data=json.dumps({"start": "35.00, -98.00", "finish": "36.20, -98.00"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertGreaterEqual(body["stations_near_route"], 1)
        self.assertEqual(body["stops"], [])
        self.assertEqual(body["total_cost"], 0)
        self.assertEqual(body["start"]["geocode_source"], "coordinates")

    @patch("fuel.services.osrm.fetch_route")
    def test_unreachable_when_nothing_is_in_range(self, fetch_route):
        fetch_route.return_value = (_route(800), 1)
        set_stop_index(StopIndex([]))
        response = self.client.post(
            "/api/route/",
            data=json.dumps({"start": {"lat": 35, "lng": -98}, "finish": {"lat": 47, "lng": -98}}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 422)
        body = response.json()
        self.assertEqual(body["error"], "no_reachable_stop")
        self.assertIn("geometry", body)
        self.assertLess(body["farthest_mile"], 800)

    def test_bad_json_and_missing_fields(self):
        bad = self.client.post("/api/route/", data="{", content_type="application/json")
        self.assertEqual(bad.status_code, 400)
        missing = self.client.post(
            "/api/route/",
            data=json.dumps({"start": "Boston, MA"}),
            content_type="application/json",
        )
        self.assertEqual(missing.status_code, 400)
        method = self.client.get("/api/route/")
        self.assertEqual(method.status_code, 405)

    def test_rejects_a_point_outside_the_united_states(self):
        response = self.client.post(
            "/api/route/",
            data=json.dumps({"start": {"lat": 48.8, "lng": 2.3}, "finish": {"lat": 35, "lng": -98}}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("United States", response.json()["error"])

    @patch("fuel.services.geocode.requests.get", side_effect=AssertionError("nominatim should not be called"))
    @patch("fuel.services.osrm.fetch_route")
    def test_city_state_is_offline_and_the_map_renders(self, fetch_route, _nominatim):
        fetch_route.return_value = (_route(90, start_lat=42.3), 1)
        response = self.client.get("/map/", {"start": "Boston, MA", "finish": "Providence, RI"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "leaflet")
        self.assertContains(response, "Fuel route")
        self.assertContains(response, '"geocode_source": "offline"')
        self.assertContains(response, '"total_cost": 0')
        self.assertEqual(fetch_route.call_count, 1)

    @patch("fuel.services.osrm.fetch_route")
    def test_router_error_is_a_502(self, fetch_route):
        from fuel.services.osrm import OsrmError

        fetch_route.side_effect = OsrmError("no route")
        response = self.client.post(
            "/api/route/",
            data=json.dumps({"start": {"lat": 35, "lng": -98}, "finish": {"lat": 36, "lng": -98}}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 502)
        self.assertIn("no route", response.json()["error"])

    @patch("fuel.services.planner.get_route")
    def test_osrm_may_retry_when_nothing_was_geocoded(self, get_route):
        get_route.return_value = (_route(80), False, 1)
        response = self.client.post(
            "/api/route/",
            data=json.dumps({"start": {"lat": 35, "lng": -98}, "finish": {"lat": 36, "lng": -97}}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(get_route.call_args.kwargs["retry"])

    @patch("fuel.services.planner.get_route")
    @patch("fuel.services.planner.locate")
    def test_osrm_does_not_retry_after_a_geocode_call(self, locate, get_route):
        def located(lat, lng, calls):
            return (
                {
                    "query": "place",
                    "label": "place",
                    "lat": lat,
                    "lng": lng,
                    "geocode_source": "nominatim",
                    "from_cache": False,
                },
                0.0,
                calls,
            )

        locate.side_effect = [located(40.7, -74.0, 1), located(34.05, -118.24, 1)]
        get_route.return_value = (_route(80, start_lat=40.7), False, 1)
        response = self.client.post(
            "/api/route/",
            data=json.dumps({"start": "an address", "finish": "another address"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(get_route.call_args.kwargs["retry"])
        self.assertEqual(response.json()["external_calls"]["geocode"], 2)
        self.assertLessEqual(response.json()["external_calls"]["total"], 3)
