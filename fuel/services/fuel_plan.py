"""Cost-optimal refuelling along a route.

The vehicle starts with a full tank. Fuel already in the tank is a sunk cost
and is not added to the trip total. Gallons are bought only at stops.

Policy (optimal for a finite tank when any amount up to a full tank may be
bought; checked against an exhaustive search in the tests):

1. Drive to the cheapest stop the current fuel can reach. Among equal prices,
   pick the farther stop so cheap fuel already in the tank is used first.
2. At that stop, look one full tank ahead.
   - If a strictly cheaper stop is in range, buy only enough to reach the
     nearest one. Tank space is saved for the cheaper fuel.
   - Otherwise fill the tank, unless the finish is inside that full tank, in
     which case buy only enough to get there. Fuel that cannot be burned
     before the finish is never purchased.
3. Repeat. If the finish is still out of range and no stop is reachable, the
   trip cannot be fueled.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

_EPS = 1e-4


@dataclass(frozen=True)
class Station:
    mile: float
    price: float
    ref: Any = None


@dataclass(frozen=True)
class Purchase:
    station: Station
    gallons: float
    cost: float
    tank_gallons_after: float


@dataclass
class FuelPlan:
    reachable: bool
    purchases: list[Purchase] = field(default_factory=list)
    total_gallons: float = 0.0
    total_cost: float = 0.0
    farthest_mile: float = 0.0
    message: str = ""


def plan_fuel(
    stations: Sequence[Station],
    destination_miles: float,
    *,
    range_miles: float = 500.0,
    mpg: float = 10.0,
    initial_range_miles: float | None = None,
) -> FuelPlan:
    if range_miles <= 0 or mpg <= 0:
        raise ValueError("range_miles and mpg must be positive")
    if destination_miles < 0:
        raise ValueError("destination_miles must be non-negative")

    capacity_gallons = range_miles / mpg
    ordered = sorted(
        (station for station in stations if _EPS < station.mile < destination_miles - _EPS),
        key=lambda station: (station.mile, station.price),
    )
    fuel_miles = range_miles if initial_range_miles is None else min(initial_range_miles, range_miles)
    if fuel_miles < 0:
        raise ValueError("initial_range_miles must be non-negative")

    position = 0.0
    purchases: list[Purchase] = []
    # Each iteration moves to a stop strictly ahead, so this cannot spin.
    for _ in range(len(ordered) + 2):
        if position >= destination_miles - _EPS:
            break
        reach = position + fuel_miles
        if reach >= destination_miles - _EPS:
            position = destination_miles
            fuel_miles = reach - destination_miles
            break

        candidates = [station for station in ordered if position + _EPS < station.mile <= reach + _EPS]
        if not candidates:
            nxt = next((station.mile for station in ordered if station.mile > reach + _EPS), None)
            detail = f" The next stop is at mile {nxt:.1f}." if nxt is not None else " There is no further stop."
            return FuelPlan(
                reachable=False,
                purchases=purchases,
                total_gallons=sum(item.gallons for item in purchases),
                total_cost=sum(item.cost for item in purchases),
                farthest_mile=reach,
                message=(
                    f"No fuel stop is reachable at mile {position:.1f}. "
                    f"The tank can reach mile {reach:.1f} of {destination_miles:.1f}.{detail}"
                ),
            )

        # Cheapest fuel we can reach without buying. Farther wins price ties.
        chosen = min(candidates, key=lambda station: (station.price, -station.mile, id(station.ref)))
        fuel_miles -= chosen.mile - position
        position = chosen.mile

        window_end = position + range_miles
        future = [station for station in ordered if position + _EPS < station.mile <= window_end + _EPS]
        cheaper = [station for station in future if station.price < chosen.price]
        if cheaper:
            need_miles = min(station.mile for station in cheaper) - position
        elif destination_miles <= window_end + _EPS:
            need_miles = destination_miles - position
        else:
            need_miles = range_miles

        buy_miles = min(max(0.0, need_miles - fuel_miles), range_miles - fuel_miles)
        fuel_miles += buy_miles
        if buy_miles > 1e-6:
            gallons = buy_miles / mpg
            purchases.append(
                Purchase(
                    station=chosen,
                    gallons=gallons,
                    cost=gallons * chosen.price,
                    tank_gallons_after=fuel_miles / mpg,
                )
            )
    else:
        return FuelPlan(
            reachable=False,
            purchases=purchases,
            total_gallons=sum(item.gallons for item in purchases),
            total_cost=sum(item.cost for item in purchases),
            farthest_mile=position + fuel_miles,
            message="Could not advance along the route.",
        )

    return FuelPlan(
        reachable=True,
        purchases=purchases,
        total_gallons=sum(item.gallons for item in purchases),
        total_cost=sum(item.cost for item in purchases),
        farthest_mile=destination_miles,
        message="",
    )


def max_station_gap(station_miles: Sequence[float], destination_miles: float) -> float:
    points = [0.0, *[mile for mile in station_miles if 0 < mile < destination_miles], destination_miles]
    points.sort()
    if len(points) < 2:
        return destination_miles
    return max(right - left for left, right in zip(points, points[1:]))
