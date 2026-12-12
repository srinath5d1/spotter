"""One trip request: locations -> route (1 OSRM call, cached) -> stations along it -> fuel plan -> response."""

import time

from django.conf import settings

from .geocoding import resolve_location
from .optimizer import plan_fuel_stops
from .routing import get_route
from .stations import stations_along_route


def plan_trip(start: str, finish: str, stop_cost: float | None = None) -> dict:
    range_miles, mpg, corridor = settings.VEHICLE_RANGE_MILES, settings.VEHICLE_MPG, settings.ROUTE_CORRIDOR_MILES
    stop_cost = settings.STOP_COST_DOLLARS if stop_cost is None else stop_cost
    started = time.perf_counter()

    origin, start_calls = resolve_location(start)
    destination, finish_calls = resolve_location(finish)
    route, route_calls = get_route(origin, destination)
    routed = time.perf_counter()

    stations = stations_along_route(route['coordinates'], route['distance_miles'], corridor)
    stops = plan_fuel_stops(stations, route['distance_miles'], range_miles, mpg, stop_cost)

    fuel_stops = [
        {
            'stop': number,
            'opis_id': stop['station']['opis_id'],
            'name': stop['station']['name'],
            'address': stop['station']['address'],
            'city': stop['station']['city'],
            'state': stop['station']['state'],
            'lat': stop['station']['lat'],
            'lon': stop['station']['lon'],
            'price_per_gallon': round(stop['station']['price'], 3),
            'mile_marker': round(stop['station']['mile'], 1),
            'off_route_miles': round(stop['station']['off_route_miles'], 1),
            'fuel_on_arrival_gallons': round(stop['fuel_on_arrival_gallons'], 2),
            'gallons': round(stop['gallons'], 2),
            'cost': round(stop['cost'], 2),
        }
        for number, stop in enumerate(stops, 1)
    ]
    total_cost = round(sum(s['cost'] for s in fuel_stops), 2)  # equals the sum of the costs shown
    gallons = sum(stop['gallons'] for stop in stops)
    fuel_used = route['distance_miles'] / mpg

    return {
        'start': origin,
        'finish': destination,
        'summary': {
            'distance_miles': round(route['distance_miles'], 1),
            'duration_hours': round(route['duration_hours'], 2),
            'total_fuel_cost': total_cost,
            'num_stops': len(fuel_stops),
            'gallons_purchased': round(gallons, 2),
            'average_price_per_gallon': round(total_cost / gallons, 3) if gallons else None,
            'fuel_used_gallons': round(fuel_used, 2),
            'fuel_left_gallons': round(max(range_miles / mpg + gallons - fuel_used, 0.0), 2),
        },
        'fuel_stops': fuel_stops,
        'assumptions': {
            'range_miles': range_miles,
            'mpg': mpg,
            'start_tank': 'full',
            'stop_cost_dollars': stop_cost,
            'corridor_miles': corridor,
        },
        'route': {'type': 'LineString', 'coordinates': route['display_coordinates']},
        'meta': {
            'external_api_calls': start_calls + finish_calls + route_calls,
            'stations_considered': len(stations),
            'routing_ms': round((routed - started) * 1000, 1),
            'total_ms': round((time.perf_counter() - started) * 1000, 1),
        },
    }
