# Loom script

Under five minutes. Screen: a terminal, Postman with `postman/fuel-route.postman_collection.json`, the map in a browser, and the repo.

## 0:00 — What this is

"This is a Django API for a 500 mile, 10 mile-per-gallon truck that starts with a full tank. You give it a start and a finish in the US. It returns the route, the stops where you should buy fuel, and the total dollars. Prices are the OPIS file in the repo. Stops have no coordinates in that file, so those are geocoded offline ahead of time, not during the request."

## 0:25 — Postman, New York to Los Angeles

Start the server if it is not running: `python manage.py runserver`.

Send **New York, NY to Los Angeles, CA**.

"One call. Scroll the response. Distance is about 2,794 miles. `total_cost` is $693.26. `total_gallons` is 229 gallons bought. `gallons_consumed` is 279, and the difference is the 50 gallons we started with. `external_calls` shows one OSRM call and zero geocoder calls, because both cities were in the offline table. `timings_ms` is under a second, and almost all of that is the router."

Point at the stops array.

"Sixteen stops. Prices fall as we go west, so we buy a little and keep moving. The interesting row is Akal Travel Center in Waco, Nebraska, around mile 1,335: a full 50 gallons at $2.799, the cheapest stop on the trip, $139.95. After that, fuel gets more expensive, so we stop topping off until we have to."

Send the same request again.

"`external_calls.total` is now 0 and the total time is about 50 milliseconds. The route was cached. We do not call OSRM twice for the same trip."

## 2:05 — Short trip

Send **Boston, MA to Providence, RI**.

"About 50 miles. `stops` is empty and `total_cost` is 0. The tank we started with covers it. There are stations near the road; we just don't need them."

## 2:25 — Map

Open `http://127.0.0.1:8000/map/?start=New York, NY&finish=Los Angeles, CA`.

"Same plan, drawn with Leaflet. The line is the route. Numbered markers are only the stops where we buy, not every station near the highway. The panel shows miles, cost, and how many external calls this page made. Click a stop and the map goes to it."

## 3:05 — Code tour

`fuel/management/commands/prepare_stops.py`

"This is offline. It drops duplicate OPIS ids, keeps the lowest price, and joins city and state to a GeoNames city file. The result is `data/stops.json`, which is already committed. A request never geocodes a stop."

`fuel/services/osrm.py`

"One driving request. `OSRM_BASE_URL` is the setting, defaulting to the public OSRM server. The response is cached. If the call fails it is retried once, but only when this request did not already call the geocoder, so the worst case is three external calls."

`fuel/services/stops_index.py`

"Stops sit in a KD-tree for the life of the process. We sample the polyline, ask the tree for stops within a few miles, then project each one onto the line to get a mile marker. The corridor default is 10 miles, because these coordinates are city centers, not the pump."

`fuel/services/fuel_plan.py`

"The refuel policy. Start full. Go to the cheapest stop you can already reach. If a cheaper stop is within a full tank, buy only enough to get there. Otherwise fill up, unless the finish is closer, in which case buy only what you will burn. The tests include an exhaustive search on random small routes, so this is not just a heuristic that looked fine once."

## 4:25 — Tests

"CI is GitHub Actions, `python manage.py test fuel`. The API tests mock OSRM, so they don't touch the network. They check the cheaper-stop choice, the cache, a short trip, an unreachable gap, and the map page."

## 4:40 — Close

"So: offline stop coordinates, one routing call, an in-memory spatial index, and a fuel plan that buys the cheap tank in Nebraska instead of dribbling expensive fuel the whole way. New York to Los Angeles, $693.26, under a second."
