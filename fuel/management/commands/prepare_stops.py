"""Deduplicate OPIS stops and geocode them offline by city and state."""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from fuel.pipeline import dedupe_fuel_rows, geocode_stops, keep_us_stops, load_city_index, read_fuel_csv


class Command(BaseCommand):
    help = (
        "Remove duplicate OPIS truck stops (keep the lowest price) and attach "
        "offline city/state coordinates. Writes data/stops.json."
    )

    def add_arguments(self, parser):
        parser.add_argument("--fuel-csv", default=str(settings.FUEL_CSV_PATH))
        parser.add_argument("--cities-csv", default=str(settings.CITIES_PATH))
        parser.add_argument("--output", default=str(settings.STOPS_PATH))

    def handle(self, *args, **options):
        fuel_path = Path(options["fuel_csv"])
        cities_path = Path(options["cities_csv"])
        output_path = Path(options["output"])
        if not fuel_path.is_file():
            raise CommandError(f"Fuel CSV not found: {fuel_path}")
        if not cities_path.is_file():
            raise CommandError(f"City CSV not found: {cities_path}")

        raw_rows = read_fuel_csv(fuel_path)
        unique = dedupe_fuel_rows(raw_rows)
        us_stops, outside_us = keep_us_stops(unique)
        index = load_city_index(cities_path)
        matched, unmatched = geocode_stops(us_stops, index)

        self.stdout.write(f"source rows: {len(raw_rows)}")
        self.stdout.write(f"unique OPIS ids: {len(unique)}")
        self.stdout.write(f"duplicates removed: {len(raw_rows) - len(unique)}")
        self.stdout.write(f"outside the US, dropped: {len(outside_us)}")
        self.stdout.write(f"geocoded: {len(matched)}")
        self.stdout.write(f"unmatched: {len(unmatched)}")
        if unmatched:
            sample = ", ".join(f"{stop['city']}, {stop['state']}" for stop in unmatched[:15])
            raise CommandError(
                f"{len(unmatched)} stops have no offline city/state coordinate ({sample}). "
                "Nothing was written."
            )

        payload = {
            "source_rows": len(raw_rows),
            "unique_opis_ids": len(unique),
            "outside_us_dropped": len(outside_us),
            "stops_written": len(matched),
            "geocode": "offline city/state via data/us_cities.csv; 50 US states and DC only",
            "stops": matched,
        }
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"wrote {len(matched)} stops to {output_path}"))
