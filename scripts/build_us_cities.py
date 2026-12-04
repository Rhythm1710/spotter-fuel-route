#!/usr/bin/env python3
"""Build data/us_cities.csv from a GeoNames dump.

GeoNames (https://www.geonames.org/) is CC-BY 4.0. Download US.zip and CA.zip
from https://download.geonames.org/export/dump/ and unzip them, then:

    python scripts/build_us_cities.py --us /path/US.txt --ca /path/CA.txt

The committed CSV is the output of that command. Runtime geocoding does not
download anything. Populated places are kept (one row per city and state, the
record with the highest population). A short list of manual rows covers fuel
file spellings and towns that GeoNames only records as an administrative seat.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fuel.pipeline import CA_PROVINCES, US_STATES, canonical_key  # noqa: E402

# GeoNames admin1 codes for Canada.
CA_ADMIN = {
    "01": "AB",
    "02": "BC",
    "03": "MB",
    "04": "NB",
    "05": "NL",
    "07": "NS",
    "08": "ON",
    "09": "PE",
    "10": "QC",
    "11": "SK",
    "12": "YT",
    "13": "NT",
    "14": "NU",
}

PRIMARY_CODES = {"PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLA5", "PPLC", "PPLG", "PPLS", "PPLL"}
SECONDARY_CODES = {"PPLX", ""}

# city, state, lat, lng, population. Added only when that key is not already
# present, so these never overwrite a real populated place.
MANUAL_PLACES = [
    ("New York", "NY", 40.71427, -74.00597, 8804190),  # GeoNames name is "New York City"
    ("Alburgh", "VT", 44.97504, -73.30013, 497),  # GeoNames spells it Alburg
    ("S Coffeyville", "OK", 36.99452, -95.62026, 772),  # South Coffeyville
    ("Hot Springs National Park", "AR", 34.50370, -93.05518, 35635),  # Hot Springs
    ("Jacumba", "CA", 32.61756, -116.18974, 561),  # Jacumba Hot Springs
    ("Sudbury", "ON", 46.49000, -80.99001, 166004),  # Greater Sudbury
    ("Pueblo Of Acoma", "NM", 34.89644, -107.58172, 0),  # Acoma Pueblo
    ("Dundee", "IL", 42.09808, -88.28286, 7395),  # West Dundee, SR-72 & SR-25
    ("Baileyville", "ME", 45.17856, -67.44160, 1456),  # town centroid
    ("Corinth", "ME", 44.98048, -69.01075, 2828),
    ("Crescent", "PA", 40.55627, -80.22856, 0),  # Township of Crescent
    ("Derby", "VT", 44.95116, -72.13687, 4464),  # Town of Derby
    ("East Lyme", "CT", 41.35555, -72.23159, 19343),
    ("Willington", "CT", 41.88955, -72.25934, 5908),
    ("Ottawa Lake", "MI", 41.77362, -83.72732, 0),
    ("Willow Beach", "AZ", 35.87026, -114.65942, 0),
]


def _state(country: str, admin1: str) -> str | None:
    if country == "US":
        return admin1 if admin1 in US_STATES else None
    return CA_ADMIN.get(admin1)


def _consume(path: Path, country: str, codes: set[str], winners: dict, only_missing: bool) -> int:
    kept = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 15 or parts[6] != "P" or parts[7] not in codes:
                continue
            state = _state(country, parts[10])
            if not state:
                continue
            name = parts[2] or parts[1]
            key = (canonical_key(name), state)
            if not key[0]:
                continue
            if only_missing and key in winners:
                continue
            try:
                lat = float(parts[4])
                lng = float(parts[5])
                population = int(parts[14] or 0)
            except ValueError:
                continue
            previous = winners.get(key)
            if previous is None or population > previous[0]:
                winners[key] = (population, lat, lng, name, state)
                kept += 1
    return kept


def build(us_path: Path, ca_path: Path) -> list[tuple]:
    winners: dict[tuple[str, str], tuple] = {}
    _consume(us_path, "US", PRIMARY_CODES, winners, only_missing=False)
    _consume(ca_path, "CA", PRIMARY_CODES, winners, only_missing=False)
    _consume(us_path, "US", SECONDARY_CODES, winners, only_missing=True)
    _consume(ca_path, "CA", SECONDARY_CODES, winners, only_missing=True)
    for city, state, lat, lng, population in MANUAL_PLACES:
        key = (canonical_key(city), state)
        if key[0] and key not in winners and state in US_STATES | CA_PROVINCES:
            winners[key] = (population, lat, lng, city, state)
    rows = list(winners.values())
    rows.sort(key=lambda item: (item[4], item[3].lower()))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--us", type=Path, required=True, help="GeoNames US.txt")
    parser.add_argument("--ca", type=Path, required=True, help="GeoNames CA.txt")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "us_cities.csv")
    args = parser.parse_args()
    rows = build(args.us, args.ca)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["city", "state", "latitude", "longitude", "population"])
        for population, lat, lng, name, state in rows:
            writer.writerow([name, state, f"{lat:.6f}", f"{lng:.6f}", population])
    print(f"wrote {len(rows)} cities to {args.output}")


if __name__ == "__main__":
    main()
