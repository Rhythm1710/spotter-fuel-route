# Fuel route

Django API that plans a drive between two places in the United States and returns the route, the cost-optimal fuel stops, and the money spent on fuel.

The vehicle has a **500 mile** range and gets **10 miles per gallon** (a 50 gallon tank). It **starts full**. Fuel already in the tank is not charged. Prices come from the OPIS truck-stop file in `data/fuel-prices.csv`.

A New York, NY to Los Angeles, CA trip measured against the public OSRM server:

| | |
| --- | --- |
| Distance | 2,793.9 miles |
| Fuel bought | 229.39 gal |
| Fuel burned | 279.39 gal (the extra 50 gal was already in the tank) |
| Cost | **$693.26** across 16 stops |
| External calls | 1 (OSRM only; both cities resolved offline) |
| Latency, data already loaded | **950 ms** the first time, **51 ms** when the route is cached |

Boston, MA to Providence, RI is 50.3 miles. The starting tank covers it, so the cost is $0.

![New York to Los Angeles, with the 16 stops where fuel is bought](docs/map-nyc-los-angeles.png)

## Quick start

Python 3.12 or newer.

```bash
python -m pip install -r requirements.txt
python manage.py check
python manage.py test fuel
python manage.py runserver
```

There is no database migrate step. Stops are loaded from `data/stops.json` into memory on server boot.

- Map: <http://127.0.0.1:8000/map/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA>
- Postman: import `postman/fuel-route.postman_collection.json` (collection variable `baseUrl` is `http://127.0.0.1:8000`)

`OSRM_BASE_URL` defaults to `https://router.project-osrm.org`. Point it at your own router for anything beyond light use. The public server is a demo.

## Assumptions

- The tank starts full. Gallons purchased and `total_cost` count only fuel bought at stops on this trip. `gallons_consumed` is `distance / mpg`, so purchased + 50 = consumed on a full-range trip.
- Range, mpg, and the corridor are configurable per request (`range_miles`, `mpg`, `corridor_miles`) and by env (`FUEL_RANGE_MILES`, `FUEL_MPG`, `FUEL_CORRIDOR_MILES`).
- A stop is a candidate when its city centroid is within **10 miles** of the route. The file has no pump coordinates, so this is a city/state geocode, not the exit itself. The mile marker is the along-route distance. The short hop off the highway is not added to the fuel burn.
- Prices are the minimum retail price for that OPIS id. Ids repeat in the source file; the higher prices are dropped.
- Start and finish must be in the US. A `City, ST` string is checked against the state. A raw lat/lng is checked against boxes for the lower 48, Alaska, and Hawaii (the lower-48 box includes a thin strip of southern Canada).
- If the finish is farther than a full tank from the start and no stop can bridge the gap, the API returns **422** with the route geometry and how far the tank can reach.

## How a trip is planned

1. Resolve start and finish. `City, ST` (or `City, State`) is looked up in the bundled city table. Anything else goes to Nominatim once and is cached. `{"lat", "lng"}` or a `"lat, lng"` string skips geocoding.
2. **One** OSRM `route` request with `overview=full` returns the road distance and the polyline. A retry happens only if that call errors, so a successful trip never makes a second routing call. The route is cached for 24 hours, keyed by coordinates rounded to 4 decimals.
3. Sample the polyline and query an in-memory KD-tree of the 6,738 stops. Each hit is projected onto the line to get a mile marker and a distance from the route. Stops outside the corridor are dropped.
4. Refuel. This is optimal for a finite tank when you may buy any amount up to full (the tests check it against an exhaustive search):
   - Drive to the cheapest stop the fuel already in the tank can reach. On a price tie, go to the farther one.
   - If a strictly cheaper stop is within a full tank, buy only enough to reach the nearest one.
   - Otherwise fill the tank, unless the finish itself is inside that tank, in which case buy only enough to get there. Fuel that would not be burned is not purchased.
   - If nothing reachable covers the next gap, stop and report it.

The New York to Los Angeles plan shows the policy. Prices fall across the Midwest, so the truck buys modest amounts and keeps moving toward cheaper fuel, then takes a **full 50 gallons at $2.799** at Akal Travel Center in Waco, NE (mile 1,335, $139.95), the cheapest stop it can use. West of there prices rise, and the last purchase is in North Las Vegas. Several buys are only a gallon or two: the next stop is slightly cheaper and still in range, so paying more than that would cost more.

Saved responses: `examples/nyc-los-angeles.json`, `examples/boston-providence.json`.

| Mile | Stop | Price | Gallons | Cost |
| --- | --- | --- | --- | --- |
| 390.6 | Sheetz #639, Youngstown, OH | 3.059 | 5.57 | 17.03 |
| 555.7 | S&G #88, Toledo, OH | 3.009 | 29.69 | 89.35 |
| 852.6 | Casey's #3686, Utica, IL | 2.969 | 24.46 | 72.64 |
| 1,097.3 | Kwik Star #932, Altoona, IA | 2.959 | 14.33 | 42.41 |
| 1,240.6 | QuikTrip #598, Omaha, NE | 2.927 | 1.86 | 5.45 |
| 1,259.2 | Kum & Go #370, Gretna, NE | 2.921 | 7.55 | 22.06 |
| 1,334.7 | Akal Travel Center, Waco, NE | 2.799 | 50.00 | 139.95 |
| 1,445.7 | AM Energy, Overton, NE | 2.899 | 11.10 | 32.18 |
| 1,458.4 | Fatdogs, Lexington, NE | 2.979 | 1.26 | 3.76 |
| 1,568.2 | Fatdogs, Ogallala, NE | 3.014 | 10.98 | 33.09 |
| 1,587.1 | Big Springs Truck and Travel, NE | 3.074 | 1.90 | 5.83 |
| 1,739.9 | 7-Eleven 42279, Keenesburg, CO | 3.149 | 15.28 | 48.10 |
| 1,771.0 | Maverik #549, Aurora, CO | 3.186 | 3.11 | 9.91 |
| 1,786.9 | PWI #502, Golden, CO | 3.199 | 1.59 | 5.10 |
| 2,119.4 | Maverik #693, Green River, UT | 3.282 | 33.25 | 109.14 |
| 2,521.4 | Maverik #674, North Las Vegas, NV | 3.282 | 17.45 | 57.26 |

459 stops fall inside the 10 mile corridor. The longest gap between those stops is 240 miles, under the 500 mile range.

## Data pipeline

`data/fuel-prices.csv` is the source file: 8,151 rows, 6,738 unique OPIS ids, no coordinates. Columns are OPIS Truckstop ID, Truckstop Name, Address, City, State, Rack ID, and Retail Price.

`python manage.py prepare_stops` deduplicates by OPIS id (lowest price wins) and geocodes each city/state **offline** against `data/us_cities.csv`. It writes `data/stops.json`. Request handling never geocodes a stop. The committed `stops.json` is the output of that command, so the server runs without regenerating it. The command exits non-zero if any city fails to match; the current file matches all 6,738.

`data/us_cities.csv` is populated places from [GeoNames](https://www.geonames.org/) (CC-BY 4.0), United States and Canada, one row per city and state, highest population kept. A handful of extra rows cover fuel-file spellings and towns GeoNames only records as an administrative seat (`New York` vs `New York City`, `Alburgh` vs `Alburg`, and similar). Rebuild from the GeoNames dumps with:

```bash
python scripts/build_us_cities.py --us US.txt --ca CA.txt
python manage.py prepare_stops
```

Name matching lowercases, strips punctuation, drops a leading "the", and treats St/Saint, Mt/Mount, and Ft/Fort as the same word. "St. Louis, MO" and "Saint Louis, Missouri" hit the same coordinate.

## API

`POST /api/route/`

```json
{
  "start": "New York, NY",
  "finish": "Los Angeles, CA"
}
```

`start` and `finish` also accept `{"lat": 40.71, "lng": -74.01}`, `{"query": "Chicago, IL"}`, or `"41.88, -87.63"`.

`200` body (fields that matter most):

| Field | Meaning |
| --- | --- |
| `geometry` | Simplified GeoJSON `LineString` for a map |
| `polyline` | Encoded polyline of that same simplified line |
| `distance_miles`, `duration_seconds` | From OSRM |
| `stops` | Where fuel is bought: name, city, price, mile marker, gallons, cost, tank level after the buy |
| `total_miles`, `total_gallons`, `total_cost` | Trip totals. `total_gallons` is gallons purchased |
| `gallons_consumed`, `initial_gallons` | Burned fuel, and the free starting tank |
| `stations_near_route`, `max_station_gap_miles` | Corridor coverage |
| `external_calls` | `osrm`, `geocode`, and `total` for this request |
| `cache` | Whether the route and each geocode were served from cache |
| `timings_ms` | Index load, geocode, OSRM, corridor search, fuel plan, geometry, total |
| `assumptions` | The tank and corridor used |

`422` means the route exists but the truck cannot reach the finish (`error` is `no_reachable_stop`, and the geometry is still included). `400` is a bad body, an unknown place, or a point outside the US. `502` means OSRM or Nominatim failed. `GET /map/` renders the same plan on a Leaflet map.

## External calls

| Input | Geocoder | Router |
| --- | --- | --- |
| `City, ST` that is in the city table (New York, Los Angeles, Boston, …) | 0 | 1 OSRM call |
| lat/lng | 0 | 1 OSRM call |
| A place the table does not know ("1600 Pennsylvania Ave") | 1 Nominatim call, then cached | 1 OSRM call |
| Same trip again | 0 | 0 (route cache) |

Stops are never geocoded at request time. A failed OSRM call is retried once. Nominatim is only the fallback, with a descriptive User-Agent, `countrycodes=us`, and a 7 day cache.

## Performance

The stop list and the KD-tree are built once per process (about 18 ms). The city table loads once (about 1.0 s) and is warmed on `runserver` startup, so a request does not pay for it. After that, a cross-country plan breaks down like this:

| | First request | Cached route |
| --- | --- | --- |
| OSRM | 870 ms | 7 ms (disk cache read) |
| Corridor search | 57 ms | 23 ms |
| Geometry simplify | 16 ms | 15 ms |
| Fuel plan | 0.5 ms | 0.5 ms |
| **Total** | **950 ms** | **51 ms** |

The saved New York response is the cached call, so its `external_calls.total` is 0. The corridor search thins the router line to about one point per mile before projecting stops, which is why 6,738 stops and a 2,800 mile line stay in the tens of milliseconds. `X-Route-Time-Ms` echoes `timings_ms.total`.

## Tests

`python manage.py test fuel` (also `.github/workflows/ci.yml`).

- Fuel-plan cases: short trip, exact range, unreachable gap, buying at the cheaper in-range stop, partial fill toward cheaper fuel, filling up when the road ahead is more expensive, and 25 random routes checked against an exhaustive search.
- Pipeline: dedupe, Saint/St matching, and the committed `stops.json` against the CSV (unique ids, prices, coordinates).
- API: OSRM is mocked. Covers the cheaper-stop choice, the route cache (the second call does not hit the router), a short trip, an unreachable trip, bad JSON, a non-US coordinate, offline city geocoding, the map page, and a router failure.

## Layout

```
config/                 Django project
fuel/pipeline.py        Dedupe and offline city matching
fuel/services/fuel_plan.py
fuel/services/stops_index.py
fuel/services/osrm.py
fuel/services/geocode.py
fuel/services/planner.py
fuel/management/commands/prepare_stops.py
fuel/templates/fuel/map.html
data/                   CSV, city table, prepared stops
examples/               Real OSRM responses
postman/                Collection
scripts/build_us_cities.py
```

`LOOM_SCRIPT.md` is a walkthrough under five minutes.
