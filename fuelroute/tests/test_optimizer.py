import random

from django.test import SimpleTestCase

from fuelroute.services import TripError
from fuelroute.services.optimizer import plan_fuel_stops


def S(name, mile, price):
    return {'name': name, 'mile': mile, 'price': price}


def plan(stations, total, stop_cost=0.0, range_miles=500, mpg=10):
    return plan_fuel_stops(stations, total, range_miles, mpg, stop_cost)


def brute_force_min_cost(stations, total_miles, range_miles, mpg, stop_cost):
    """
    Exact minimum of fuel cost + stop_cost per stop, trying every whole number of miles of fuel at
    every station (dynamic program over fuel on arrival). Full tank at the start. None if impossible.
    Independent of the optimizer; small integer routes only.
    """
    nodes = [(0, None)] + sorted((s['mile'], s['price']) for s in stations) + [(total_miles, None)]
    best = {range_miles: 0.0}                   # fuel on arrival -> cheapest way to get here
    for (mile, price), (next_mile, _) in zip(nodes, nodes[1:]):
        reached = {}
        for arrival, cost in best.items():
            for fuel in (range(arrival, range_miles + 1) if price is not None else [arrival]):
                bought = fuel - arrival
                new_cost = cost + (bought / mpg * price + stop_cost if bought else 0)
                left = fuel - (next_mile - mile)
                if left >= 0 and new_cost < reached.get(left, float('inf')):
                    reached[left] = new_cost
        if not reached:
            return None
        best = reached
    return min(best.values())


class ExampleTests(SimpleTestCase):
    """Small routes worked out by hand: 500-mile range, 10 mpg (50-gallon tank), full tank at the start."""

    def test_trip_within_range_needs_no_stop(self):
        self.assertEqual(plan([S('A', 100, 3.0), S('B', 300, 2.5)], total=450), [])

    def test_skips_expensive_station_and_buys_just_enough_at_cheaper_one(self):
        # Arrive at B (mile 450) with 50 miles of fuel; 100 more needed to the finish -> 10 gal at $2.
        stops = plan([S('A', 100, 3.0), S('B', 450, 2.0)], total=600)
        self.assertEqual([(s['station']['name'], round(s['gallons'], 6), round(s['cost'], 6)) for s in stops],
                         [('B', 10, 20)])
        self.assertAlmostEqual(stops[0]['fuel_on_arrival_gallons'], 5)

    def test_fills_up_where_fuel_is_cheapest_in_reach(self):
        # A ($2) is the cheapest in reach: fill up (40 gal). C is out of reach from A, so stop at B ($4)
        # for just enough to get to C (10 gal), then C ($3) to the finish (20 gal). $80 + $40 + $60.
        stops = plan([S('A', 400, 2.0), S('B', 800, 4.0), S('C', 1000, 3.0)], total=1200)
        self.assertEqual([(s['station']['name'], round(s['gallons'], 6)) for s in stops], [('A', 40), ('B', 10), ('C', 20)])
        self.assertAlmostEqual(sum(s['cost'] for s in stops), 180)

    def test_prefers_further_station_on_price_tie(self):
        # Fill up at S ($2); T1 and T2 both cost $3. Going on to T2 costs the same ($140) and saves a stop.
        stops = plan([S('S', 100, 2.0), S('T1', 300, 3.0), S('T2', 550, 3.0)], total=1000)
        self.assertEqual([s['station']['name'] for s in stops], ['S', 'T2'])

    def test_gap_longer_than_range(self):
        with self.assertRaisesMessage(TripError, 'between mile 100 and mile 700'):
            plan([S('A', 100, 3.0), S('B', 700, 3.0)], total=900)
        with self.assertRaises(TripError):
            plan([], total=501)

    def test_stations_outside_the_route_are_ignored(self):
        self.assertEqual(plan([S('X', -5, 1.0), S('Y', 900, 1.0)], total=400), [])


class StopCostTests(SimpleTestCase):
    # Pure cheapest: A $6.20 (2 gal, just enough to reach the slightly cheaper B), B $24.40, C $145, D $32
    # = $207.60 in 4 stops. Skipping B costs $0.40 more (A sells 10 gal instead of 2) but saves a stop.
    STATIONS = [S('A', 460, 3.10), S('B', 520, 3.05), S('C', 600, 2.90), S('D', 1000, 3.20)]

    def test_zero_stop_cost_is_pure_cheapest(self):
        stops = plan(self.STATIONS, 1200, stop_cost=0)
        self.assertEqual([s['station']['name'] for s in stops], ['A', 'B', 'C', 'D'])
        self.assertAlmostEqual(sum(s['cost'] for s in stops), 207.60)

    def test_stop_cost_drops_top_up_stop(self):
        stops = plan(self.STATIONS, 1200, stop_cost=10)
        self.assertEqual([(s['station']['name'], round(s['gallons'], 6)) for s in stops], [('A', 10), ('C', 50), ('D', 10)])
        self.assertAlmostEqual(sum(s['cost'] for s in stops), 208.00)  # the fuel bill; the $10 only steers the choice

    def test_stop_cost_never_makes_a_trip_infeasible(self):
        self.assertEqual(len(plan([S('A', 100, 3.0)], 550, stop_cost=1000)), 1)
        with self.assertRaises(TripError):
            plan([S('A', 100, 3.0)], 700, stop_cost=10)


class BruteForceTests(SimpleTestCase):
    def test_random_routes(self):
        """On 1,000 random routes, fuel cost + stop cost equals the brute-force optimum, and the tank never runs dry."""
        rng = random.Random(20261211)
        feasible = infeasible = 0
        for _ in range(1000):
            range_miles, total, mpg = rng.randint(8, 30), rng.randint(1, 100), rng.choice([1, 4, 10])
            stations = [S(f'S{k}', rng.randint(0, total), round(rng.uniform(2.5, 4.5), 2)) for k in range(rng.randint(0, 15))]
            stop_cost = rng.choice([0, 0.05, 0.5, 2, 10])
            case = f'{stations=} {total=} {range_miles=} {mpg=} {stop_cost=}'

            expected = brute_force_min_cost(stations, total, range_miles, mpg, stop_cost)
            if expected is None:
                infeasible += 1
                with self.assertRaises(TripError, msg=case):
                    plan(stations, total, stop_cost, range_miles, mpg)
                continue
            feasible += 1
            stops = plan(stations, total, stop_cost, range_miles, mpg)
            self.assertAlmostEqual(sum(s['cost'] for s in stops) + stop_cost * len(stops), expected, places=6, msg=case)

            fuel, mile = float(range_miles), 0.0     # replay the plan
            for stop in stops:
                fuel -= stop['station']['mile'] - mile
                self.assertAlmostEqual(stop['fuel_on_arrival_gallons'] * mpg, fuel, places=6, msg=case)
                fuel += stop['gallons'] * mpg
                self.assertLessEqual(fuel, range_miles + 1e-9, msg=case)
                mile = stop['station']['mile']
            self.assertGreaterEqual(fuel - (total - mile), -1e-9, msg=case)
        self.assertGreater(feasible, 300)
        self.assertGreater(infeasible, 50)
