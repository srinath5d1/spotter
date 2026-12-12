import math
from decimal import Decimal
from unittest import mock

import requests
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from fuelroute.models import FuelStation
from fuelroute.services.stations import all_stations

# Trips run along latitude 40 between longitudes -100 and -80 (about 1,060 miles), given as
# "lat,lon" so the tests never need a geocoder.
START, FINISH = '40.0,-100.0', '40.0,-80.0'
LAT = 40.0


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload, self.status_code = payload, status_code

    def json(self):
        return self._payload


def straight_road(url, **kwargs):
    """Fake OSRM: a straight road between the two requested points."""
    (lon1, lat1), (lon2, lat2) = [map(float, point.split(',')) for point in url.rsplit('/', 1)[1].split(';')]
    points = [[lon1 + (lon2 - lon1) * i / 400, lat1 + (lat2 - lat1) * i / 400] for i in range(401)]
    miles = math.hypot((lon2 - lon1) * 69.17 * math.cos(math.radians(lat1)), (lat2 - lat1) * 69.17)
    return FakeResponse({'code': 'Ok', 'routes': [{
        'geometry': {'type': 'LineString', 'coordinates': points},
        'distance': miles * 1609.344, 'duration': miles * 60,
    }]})


class RouteApiTestCase(TestCase):
    # (name, longitude, price): mile markers about 53, 239, 424, 636 and 848.
    STATIONS = [('A', -99.0, '3.50'), ('B', -95.5, '3.20'), ('C', -92.0, '2.90'), ('D', -88.0, '3.40'), ('E', -84.0, '3.00')]

    def setUp(self):
        cache.clear()
        for opis_id, (name, lon, price) in enumerate(self.STATIONS, 1):
            FuelStation.objects.create(opis_id=opis_id, name=name, address='I-80', city='Town', state='NE',
                                       retail_price=Decimal(price), latitude=LAT, longitude=lon, geocode_source='place')
        FuelStation.objects.create(opis_id=99, name='Far', city='Town', state='KS', retail_price=Decimal('1.00'),
                                   latitude=LAT - 1, longitude=-90.0, geocode_source='place')  # ~69 mi off the route
        all_stations.cache_clear()
        self.addCleanup(all_stations.cache_clear)
        patcher = mock.patch('fuelroute.services.routing.requests.get', side_effect=straight_road)
        self.osrm = patcher.start()
        self.addCleanup(patcher.stop)

    def get_route(self, **params):
        return self.client.get(reverse('fuelroute:route'), {'start': START, 'finish': FINISH, **params},
                               HTTP_ACCEPT='application/json')


class RoutePlanTests(RouteApiTestCase):
    def test_plans_trip_with_cheapest_stops(self):
        response = self.get_route()
        self.assertEqual(response.status_code, 200)
        data = response.json()

        # Full tank -> C ($2.90, cheapest in reach: fill up) -> E ($3.00, cheaper than D) -> finish.
        self.assertEqual([s['name'] for s in data['fuel_stops']], ['C', 'E'])
        summary = data['summary']
        self.assertAlmostEqual(summary['distance_miles'], 1060, delta=5)
        self.assertEqual(summary['num_stops'], 2)
        self.assertAlmostEqual(summary['total_fuel_cost'], sum(s['cost'] for s in data['fuel_stops']), places=2)
        self.assertAlmostEqual(summary['fuel_used_gallons'], summary['distance_miles'] / 10, places=1)
        self.assertAlmostEqual(summary['gallons_purchased'] + 50, summary['fuel_used_gallons'], delta=0.05)
        for stop in data['fuel_stops']:
            self.assertAlmostEqual(stop['cost'], stop['gallons'] * stop['price_per_gallon'], delta=0.02)
        self.assertEqual(data['meta']['stations_considered'], 5)
        self.assertEqual(data['assumptions']['stop_cost_dollars'], 10)
        self.assertEqual(data['route']['type'], 'LineString')

    def test_one_routing_call_then_cache(self):
        first = self.get_route().json()
        second = self.get_route().json()
        self.assertEqual((first['meta']['external_api_calls'], second['meta']['external_api_calls']), (1, 0))
        self.assertEqual(self.osrm.call_count, 1)
        self.assertEqual(first['fuel_stops'], second['fuel_stops'])

    def test_post_json(self):
        response = self.client.post(reverse('fuelroute:route'), {'start': START, 'finish': FINISH, 'stop_cost': 0},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['assumptions']['stop_cost_dollars'], 0)

    def test_short_trip_needs_no_stops(self):
        data = self.get_route(finish='40.0,-95.0').json()
        self.assertEqual((data['fuel_stops'], data['summary']['total_fuel_cost']), ([], 0))

    def test_map_url_opens_map_without_another_routing_call(self):
        map_url = self.get_route(stop_cost=0).json()['map_url']
        self.assertRegex(map_url, r'^http://testserver/api/route/map/\?start=.*&finish=.*&stop_cost=0$')
        response = self.client.get(map_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="plan-data"')
        self.assertContains(response, 'data-stop="', count=2)
        self.assertEqual(self.osrm.call_count, 1)


class RouteErrorTests(RouteApiTestCase):
    def assertError(self, response, status_code, code):
        self.assertEqual(response.status_code, status_code, response.content)
        self.assertEqual(response.json()['error']['code'], code)

    def test_invalid_parameters(self):
        response = self.client.get(reverse('fuelroute:route'), {'start': START}, HTTP_ACCEPT='application/json')
        self.assertEqual((response.status_code, list(response.json())), (400, ['finish']))
        self.assertEqual(self.get_route(stop_cost=-1).status_code, 400)
        response = self.client.post(reverse('fuelroute:route'), '{"start": ', content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_location_outside_usa(self):
        self.assertError(self.get_route(start='51.5,-0.12'), 400, 'invalid_location')
        self.assertEqual(self.osrm.call_count, 0)

    def test_gap_longer_than_range(self):
        FuelStation.objects.exclude(name='A').delete()
        all_stations.cache_clear()
        self.assertError(self.get_route(), 422, 'no_fuel_in_range')

    def test_no_drivable_route(self):
        self.osrm.side_effect = lambda *args, **kwargs: FakeResponse({'code': 'NoRoute', 'message': 'Impossible route'}, 400)
        self.assertError(self.get_route(), 422, 'no_route')

    def test_routing_timeout(self):
        self.osrm.side_effect = requests.Timeout()
        self.assertError(self.get_route(), 504, 'upstream_timeout')

    def test_routing_server_error(self):
        self.osrm.side_effect = lambda *args, **kwargs: FakeResponse({'code': 'Error', 'message': 'boom'}, 500)
        self.assertError(self.get_route(), 502, 'upstream_error')

    def test_map_page_shows_errors_and_empty_form(self):
        response = self.client.get(reverse('fuelroute:route-map'), {'start': 'Toronto, ON', 'finish': FINISH})
        self.assertContains(response, 'is not a US state code', status_code=400)
        empty_form = self.client.get(reverse('fuelroute:route-map'))
        self.assertContains(empty_form, 'list="cities"', count=2)              # Start and Finish suggest cities
        self.assertContains(empty_form, '<option value="New York, NY">')
