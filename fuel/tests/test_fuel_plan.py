"""The refuel policy, including a check against an exhaustive search."""

import math
import random
from functools import lru_cache

from django.test import SimpleTestCase

from fuel.services.fuel_plan import Station, plan_fuel

MPG = 10.0


def _oracle(stations, destination, range_miles, mpg=MPG):
    """Minimum cost by trying every sensible fill amount. Small instances only."""
    points = [(0.0, None)]
    for station in sorted(stations, key=lambda item: item.mile):
        if 1e-6 < station.mile < destination - 1e-6:
            points.append((station.mile, station.price))
    points.append((destination, None))

    @lru_cache(None)
    def cost(index, fuel_thousandths):
        fuel = fuel_thousandths / 1000.0
        mile, price = points[index]
        if mile + fuel >= destination - 1e-3:
            return 0.0
        buys = {0.0}
        if price is not None:
            buys.add(max(0.0, range_miles - fuel))
            for later in range(index + 1, len(points)):
                distance = points[later][0] - mile
                if distance <= range_miles + 1e-6:
                    buys.add(max(0.0, distance - fuel))
                else:
                    break
        best = math.inf
        for buy in buys:
            if fuel + buy > range_miles + 1e-3:
                continue
            spent = (buy / mpg) * (price or 0.0)
            if price is None and buy > 1e-6:
                continue
            new_fuel = fuel + buy
            for later in range(index + 1, len(points)):
                distance = points[later][0] - mile
                if distance > new_fuel + 1e-3:
                    break
                if points[later][0] >= destination - 1e-3:
                    best = min(best, spent)
                    break
                remaining = cost(later, int(round((new_fuel - distance) * 1000)))
                if remaining < math.inf:
                    best = min(best, spent + remaining)
        return best

    return cost(0, int(round(range_miles * 1000)))


class FuelPlanTests(SimpleTestCase):
    def test_short_trip_buys_nothing(self):
        plan = plan_fuel([], 120, range_miles=500, mpg=MPG)
        self.assertTrue(plan.reachable)
        self.assertEqual(plan.purchases, [])
        self.assertEqual(plan.total_cost, 0)

    def test_exact_range_buys_nothing(self):
        plan = plan_fuel([Station(100, 4.0)], 500, range_miles=500, mpg=MPG)
        self.assertTrue(plan.reachable)
        self.assertEqual(plan.purchases, [])

    def test_gap_larger_than_the_tank_is_unreachable(self):
        plan = plan_fuel([Station(100, 3.0)], 700, range_miles=500, mpg=MPG)
        self.assertFalse(plan.reachable)
        self.assertIn("mile", plan.message)
        self.assertGreater(plan.farthest_mile, 500)

    def test_buys_at_the_cheaper_stop_inside_the_first_tank(self):
        # Both stops are reachable on the starting tank. Buy at the cheap one,
        # and only enough to finish: 150 miles left, 50 miles already in the tank.
        stations = [Station(200, 5.0, ref="expensive"), Station(450, 3.0, ref="cheap")]
        plan = plan_fuel(stations, 600, range_miles=500, mpg=MPG)
        self.assertTrue(plan.reachable)
        self.assertEqual(len(plan.purchases), 1)
        self.assertEqual(plan.purchases[0].station.ref, "cheap")
        self.assertAlmostEqual(plan.purchases[0].gallons, 10.0, places=4)
        self.assertAlmostEqual(plan.total_cost, 30.0, places=4)

    def test_partial_fill_to_reach_cheaper_fuel(self):
        # Cannot reach the $2 stop on the starting tank. Buy just enough of the
        # $4 fuel to get there, then buy the rest at $2.
        stations = [Station(200, 4.0, ref="dear"), Station(600, 2.0, ref="cheap")]
        plan = plan_fuel(stations, 700, range_miles=500, mpg=MPG)
        self.assertTrue(plan.reachable)
        self.assertEqual([item.station.ref for item in plan.purchases], ["dear", "cheap"])
        self.assertAlmostEqual(plan.purchases[0].gallons, 10.0, places=4)
        self.assertAlmostEqual(plan.purchases[1].gallons, 10.0, places=4)
        self.assertAlmostEqual(plan.total_cost, 60.0, places=4)

    def test_fills_up_when_the_next_fuel_is_more_expensive(self):
        stations = [Station(100, 3.0, ref="cheap"), Station(400, 5.0, ref="dear")]
        plan = plan_fuel(stations, 800, range_miles=500, mpg=MPG)
        self.assertTrue(plan.reachable)
        self.assertEqual(plan.purchases[0].station.ref, "cheap")
        # Arrived with 40 gallons, tank holds 50, so 10 gallons of the cheap fuel.
        self.assertAlmostEqual(plan.purchases[0].gallons, 10.0, places=4)
        self.assertEqual(plan.purchases[1].station.ref, "dear")
        self.assertAlmostEqual(plan.total_cost, 10 * 3 + 20 * 5, places=4)

    def test_station_exactly_at_the_range_limit_is_reachable(self):
        plan = plan_fuel([Station(500, 3.5)], 600, range_miles=500, mpg=MPG)
        self.assertTrue(plan.reachable)
        self.assertEqual(len(plan.purchases), 1)
        self.assertAlmostEqual(plan.purchases[0].gallons, 10.0, places=4)

    def test_does_not_buy_fuel_that_will_not_be_burned(self):
        plan = plan_fuel([Station(100, 4.0)], 150, range_miles=500, mpg=MPG)
        # Starting tank already covers 150 miles, so this stop is never used.
        self.assertEqual(plan.purchases, [])

    def test_matches_exhaustive_search_on_random_routes(self):
        rng = random.Random(7)
        for _ in range(25):
            destination = rng.uniform(180, 650)
            tank = rng.choice([120.0, 200.0, 350.0])
            mile = rng.uniform(15, tank * 0.8)
            stations = []
            while mile < destination - 10 and len(stations) < 7:
                stations.append(Station(mile, round(rng.uniform(2.0, 6.0), 2)))
                mile += rng.uniform(20, tank * 0.75)
            plan = plan_fuel(stations, destination, range_miles=tank, mpg=MPG)
            optimal = _oracle(stations, destination, tank, MPG)
            if math.isinf(optimal):
                self.assertFalse(plan.reachable)
            else:
                self.assertTrue(plan.reachable, plan.message)
                self.assertAlmostEqual(plan.total_cost, optimal, delta=0.05)
