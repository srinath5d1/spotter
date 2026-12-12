import math
from decimal import Decimal

from django.test import TestCase

from fuelroute.models import FuelStation
from fuelroute.services.stations import all_stations, stations_along_route

LAT = 40.0
MILES_PER_DEGREE_LON = 69.17 * math.cos(math.radians(LAT))
# A straight east-west road along latitude 40, from longitude -100 to -96 (about 212 miles).
ROUTE = [[-100 + i * 0.04, LAT] for i in range(101)]
LENGTH = 4 * MILES_PER_DEGREE_LON


class StationsAlongRouteTests(TestCase):
    def setUp(self):
        for opis_id, lat, lon in [
            (1, LAT, -99.0),          # on the road, ~53 mi in
            (2, LAT + 0.07, -98.0),   # ~4.8 mi north of the road
            (3, LAT - 0.2, -97.5),    # ~13.8 mi south: outside a 10-mile corridor
            (4, LAT, -95.0),          # beyond the end of the road
            (5, LAT, -100.0),         # at the start
            (6, 35.0, -90.0),         # far away
        ]:
            FuelStation.objects.create(opis_id=opis_id, name=f'S{opis_id}', city='Town', state='NE',
                                       retail_price=Decimal('3.00'), latitude=lat, longitude=lon, geocode_source='place')
        all_stations.cache_clear()
        self.addCleanup(all_stations.cache_clear)

    def test_keeps_stations_within_corridor_in_route_order(self):
        found = stations_along_route(ROUTE, LENGTH, corridor_miles=10)
        self.assertEqual([s['opis_id'] for s in found], [5, 1, 2])
        self.assertIn(3, [s['opis_id'] for s in stations_along_route(ROUTE, LENGTH, corridor_miles=15)])

    def test_mile_markers_and_distance_off_route(self):
        found = {s['opis_id']: s for s in stations_along_route(ROUTE, LENGTH, corridor_miles=10)}
        self.assertAlmostEqual(found[5]['mile'], 0, delta=0.3)
        self.assertAlmostEqual(found[1]['mile'], MILES_PER_DEGREE_LON, delta=0.5)
        self.assertLess(found[1]['off_route_miles'], 0.3)
        self.assertAlmostEqual(found[2]['off_route_miles'], 0.07 * 69.17, delta=0.2)

    def test_mile_markers_scaled_to_router_distance(self):
        found = {s['opis_id']: s for s in stations_along_route(ROUTE, LENGTH * 1.1, corridor_miles=10)}
        self.assertAlmostEqual(found[1]['mile'], MILES_PER_DEGREE_LON * 1.1, delta=0.6)

    def test_nothing_nearby(self):
        self.assertEqual(stations_along_route([[-120, 45], [-119.9, 45]], 5, corridor_miles=10), [])
        self.assertEqual(stations_along_route(ROUTE[:1], 0, corridor_miles=10), [])
