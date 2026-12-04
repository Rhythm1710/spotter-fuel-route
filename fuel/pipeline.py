"""Offline fuel-stop cleaning and city/state geocoding.

Stop coordinates are resolved only while preparing data. Request handling
reads the coordinates this module already wrote; it does not geocode stops.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from pathlib import Path

# Token replacements applied to both the city table and incoming names so
# "St. Louis" and "Saint Louis" land on the same key.
_TOKEN_ALIASES = {
    "st": "saint",
    "ste": "sainte",
    "mt": "mount",
    "ft": "fort",
}

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID",
    "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO",
    "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA",
    "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
}

CA_PROVINCES = {
    "AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT",
}

STATE_NAMES = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
    "alberta": "AB",
    "british columbia": "BC",
    "manitoba": "MB",
    "new brunswick": "NB",
    "newfoundland and labrador": "NL",
    "nova scotia": "NS",
    "northwest territories": "NT",
    "nunavut": "NU",
    "ontario": "ON",
    "prince edward island": "PE",
    "quebec": "QC",
    "saskatchewan": "SK",
    "yukon": "YT",
}

# A city record is (population, latitude, longitude, display name).
CityHit = tuple[int, float, float, str]
CityIndex = dict[tuple[str, str], CityHit]


def normalize_name(name: str) -> str:
    """Lowercase ASCII city key: punctuation stripped, 'the' dropped."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    text = text.lower().replace(".", " ").replace("'", "").replace("`", "")
    text = text.replace("-", " ")
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if text.startswith("the "):
        text = text[4:]
    return text


def _expand_tokens(text: str) -> str:
    return " ".join(_TOKEN_ALIASES.get(token, token) for token in text.split())


def name_keys(name: str) -> list[str]:
    """Lookup keys for a city, most specific first."""
    base = normalize_name(name)
    if not base:
        return []
    expanded = _expand_tokens(base)
    keys: list[str] = []
    for value in (base, expanded, base.replace(" ", ""), expanded.replace(" ", "")):
        if value and value not in keys:
            keys.append(value)
    return keys


def canonical_key(name: str) -> str:
    base = normalize_name(name)
    expanded = _expand_tokens(base)
    return expanded or base


def normalize_state(value: str) -> str | None:
    text = value.strip().lower().replace(".", "")
    text = re.sub(r"\s+", " ", text)
    if text in STATE_NAMES:
        return STATE_NAMES[text]
    code = text.upper()
    if code in US_STATES or code in CA_PROVINCES:
        return code
    return None


def parse_place(query: str) -> tuple[str, str] | None:
    """Split 'City, ST' or 'City ST' into (city, state abbrev)."""
    text = query.strip()
    text = re.sub(r",?\s+(usa|u\.s\.a\.|united states)$", "", text, flags=re.IGNORECASE)
    text = text.strip(" ,")
    if not text:
        return None
    if "," in text:
        city, state = text.rsplit(",", 1)
        code = normalize_state(state)
        if code and city.strip():
            return city.strip(), code
        return None
    parts = text.split()
    for size in (3, 2, 1):
        if len(parts) <= size:
            continue
        code = normalize_state(" ".join(parts[-size:]))
        if code:
            city = " ".join(parts[:-size]).strip()
            if city:
                return city, code
    return None


def load_city_index(path: str | Path) -> CityIndex:
    """Load data/us_cities.csv. Highest population wins for each name key."""
    index: CityIndex = {}
    with Path(path).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            state = (row.get("state") or "").strip().upper()
            name = (row.get("city") or "").strip()
            if not state or not name:
                continue
            try:
                lat = float(row["latitude"])
                lng = float(row["longitude"])
                population = int(float(row.get("population") or 0))
            except (KeyError, TypeError, ValueError):
                continue
            record: CityHit = (population, lat, lng, name)
            for key in name_keys(name):
                previous = index.get((key, state))
                if previous is None or population > previous[0]:
                    index[(key, state)] = record
    return index


def lookup_city(index: CityIndex, city: str, state: str) -> tuple[float, float, str] | None:
    code = normalize_state(state) or state.strip().upper()
    for key in name_keys(city):
        hit = index.get((key, code))
        if hit is not None:
            _population, lat, lng, display = hit
            return lat, lng, display
    return None


def dedupe_fuel_rows(rows: list[dict[str, str]]) -> list[dict]:
    """One row per OPIS id, keeping the lowest retail price."""
    best: dict[str, dict] = {}
    for row in rows:
        opis = str(row["OPIS Truckstop ID"]).strip()
        try:
            price = float(row["Retail Price"])
        except (KeyError, TypeError, ValueError):
            continue
        current = best.get(opis)
        if current is not None and price >= current["price"]:
            continue
        opis_id: int | str
        opis_id = int(opis) if opis.isdigit() else opis
        best[opis] = {
            "opis_id": opis_id,
            "name": (row.get("Truckstop Name") or "").strip(),
            "address": (row.get("Address") or "").strip(),
            "city": re.sub(r"\s+", " ", (row.get("City") or "").strip()),
            "state": (row.get("State") or "").strip().upper(),
            "rack_id": (row.get("Rack ID") or "").strip(),
            "price": price,
        }
    return sorted(best.values(), key=lambda item: (isinstance(item["opis_id"], str), item["opis_id"]))


def read_fuel_csv(path: str | Path) -> list[dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def keep_us_stops(stops: list[dict]) -> tuple[list[dict], list[dict]]:
    """Keep the 50 states and DC. Drop Canadian provinces and anything else.

    A city centroid in Ontario can sit a couple of miles from a Michigan
    highway, so those stops would otherwise pull a US route across the border.
    """
    kept: list[dict] = []
    dropped: list[dict] = []
    for stop in stops:
        if stop.get("state") in US_STATES:
            kept.append(stop)
        else:
            dropped.append(stop)
    return kept, dropped


def geocode_stops(stops: list[dict], index: CityIndex) -> tuple[list[dict], list[dict]]:
    matched: list[dict] = []
    unmatched: list[dict] = []
    for stop in stops:
        hit = lookup_city(index, stop["city"], stop["state"])
        if hit is None:
            unmatched.append(stop)
            continue
        lat, lng, _display = hit
        matched.append({**stop, "lat": round(lat, 6), "lng": round(lng, 6)})
    return matched, unmatched
