import json
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from fuel.pipeline import (
    US_STATES,
    canonical_key,
    dedupe_fuel_rows,
    geocode_stops,
    keep_us_stops,
    load_city_index,
    lookup_city,
    name_keys,
    parse_place,
    read_fuel_csv,
)

ROOT = Path(settings.BASE_DIR)


class PipelineTests(SimpleTestCase):
    def test_name_keys_collapse_saint_and_the(self):
        self.assertIn("saint louis", name_keys("St. Louis"))
        self.assertIn("saint louis", name_keys("Saint Louis"))
        self.assertEqual(canonical_key("The Bronx"), "bronx")
        self.assertEqual(canonical_key("Bronx"), "bronx")

    def test_parse_place_accepts_state_names(self):
        self.assertEqual(parse_place("New York, NY"), ("New York", "NY"))
        self.assertEqual(parse_place("New York, New York"), ("New York", "NY"))
        self.assertEqual(parse_place("Los Angeles CA"), ("Los Angeles", "CA"))
        self.assertEqual(parse_place("Washington, D.C."), ("Washington", "DC"))
        self.assertIsNone(parse_place("somewhere"))

    def test_dedupe_keeps_the_lowest_price(self):
        rows = [
            {
                "OPIS Truckstop ID": "10",
                "Truckstop Name": "HIGH",
                "Address": "I-80",
                "City": "Ames",
                "State": "IA",
                "Rack ID": "1",
                "Retail Price": "3.50",
            },
            {
                "OPIS Truckstop ID": "10",
                "Truckstop Name": "LOW",
                "Address": "I-80 EXIT 1",
                "City": "Ames  ",
                "State": "ia",
                "Rack ID": "1",
                "Retail Price": "3.10",
            },
            {
                "OPIS Truckstop ID": "11",
                "Truckstop Name": "OTHER",
                "Address": "US-30",
                "City": "Boone",
                "State": "IA",
                "Rack ID": "2",
                "Retail Price": "3.20",
            },
        ]
        deduped = dedupe_fuel_rows(rows)
        self.assertEqual([item["opis_id"] for item in deduped], [10, 11])
        kept = deduped[0]
        self.assertEqual(kept["name"], "LOW")
        self.assertEqual(kept["price"], 3.10)
        self.assertEqual(kept["city"], "Ames")
        self.assertEqual(kept["state"], "IA")

    def test_lookup_uses_a_tiny_index(self):
        index = {}
        # Same shape load_city_index produces: population, lat, lng, display.
        for key in name_keys("Saint Louis"):
            index[(key, "MO")] = (100, 38.63, -90.2, "Saint Louis")
        hit = lookup_city(index, "St. Louis", "MO")
        self.assertEqual(hit[0], 38.63)
        matched, unmatched = geocode_stops(
            [{"opis_id": 1, "city": "St. Louis", "state": "Missouri", "price": 3}],
            index,
        )
        self.assertEqual(len(matched), 1)
        self.assertEqual(unmatched, [])
        self.assertEqual(matched[0]["lat"], 38.63)

    def test_committed_stops_match_the_csv(self):
        raw = read_fuel_csv(ROOT / "data" / "fuel-prices.csv")
        deduped = dedupe_fuel_rows(raw)
        us_stops, dropped = keep_us_stops(deduped)
        payload = json.loads((ROOT / "data" / "stops.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["unique_opis_ids"], len(deduped))
        self.assertEqual(payload["outside_us_dropped"], len(dropped))
        self.assertEqual(payload["outside_us_dropped"], 112)
        self.assertEqual(payload["stops_written"], len(us_stops))
        self.assertEqual(len(us_stops), 6626)
        by_id = {stop["opis_id"]: stop for stop in payload["stops"]}
        self.assertEqual(set(by_id), {row["opis_id"] for row in us_stops})
        for row in us_stops:
            stop = by_id[row["opis_id"]]
            self.assertAlmostEqual(stop["price"], row["price"])
            self.assertEqual(stop["state"], row["state"])
            self.assertEqual(stop["city"], row["city"])
            self.assertGreaterEqual(stop["lat"], 18)
            self.assertLessEqual(stop["lat"], 72)
            self.assertLess(stop["lng"], -50)
            self.assertGreater(stop["lng"], -170)

    def test_index_has_no_stops_outside_the_us(self):
        payload = json.loads((ROOT / "data" / "stops.json").read_text(encoding="utf-8"))
        states = {stop["state"] for stop in payload["stops"]}
        self.assertTrue(states <= US_STATES)
        for province in ("AB", "BC", "MB", "NB", "NS", "ON", "QC", "SK", "YT"):
            self.assertNotIn(province, states)
        self.assertEqual(len(payload["stops"]), 6626)

    def test_major_cities_resolve_offline(self):
        index = load_city_index(ROOT / "data" / "us_cities.csv")
        for city, state in (
            ("New York", "NY"),
            ("Los Angeles", "CA"),
            ("Boston", "MA"),
            ("Providence", "RI"),
            ("Chicago", "IL"),
        ):
            hit = lookup_city(index, city, state)
            self.assertIsNotNone(hit, f"{city}, {state}")
            lat, lng, _display = hit
            self.assertGreater(lat, 20)
            self.assertLess(lng, 0)
