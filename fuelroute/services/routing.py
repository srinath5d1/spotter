"""Driving route from the public OSRM server (free, no API key): one request per trip, cached for a day."""

import requests
from django.conf import settings
from django.core.cache import cache

from . import TripError

MAX_DISPLAY_POINTS = 3000


def get_route(start: dict, finish: dict) -> tuple[dict, int]:
    """
    Returns ({coordinates, display_coordinates, distance_miles, duration_hours}, external API calls made).
    `coordinates` is the full road line as [[lon, lat], ...]; `display_coordinates` is a lighter copy for maps.
    """
    cache_key = f"osrm:{start['lat']:.5f},{start['lon']:.5f};{finish['lat']:.5f},{finish['lon']:.5f}"
    route = cache.get(cache_key)
    if route:
        return route, 0

    url = (f"{settings.OSRM_BASE_URL.rstrip('/')}/route/v1/driving/"
           f"{start['lon']:.6f},{start['lat']:.6f};{finish['lon']:.6f},{finish['lat']:.6f}")
    try:
        response = requests.get(url, params={'overview': 'full', 'geometries': 'geojson'}, timeout=15)
        payload = response.json()
    except requests.Timeout as exc:
        raise TripError(504, 'upstream_timeout', 'The routing service (OSRM) timed out. Please try again.') from exc
    except (requests.RequestException, ValueError) as exc:
        raise TripError(502, 'upstream_error', f'The routing service (OSRM) failed: {exc}') from exc

    if payload.get('code') in ('NoRoute', 'NoSegment'):
        raise TripError(422, 'no_route', 'No drivable route was found between these locations.')
    if response.status_code != 200 or payload.get('code') != 'Ok':
        raise TripError(502, 'upstream_error',
                        f"The routing service (OSRM) returned an error: {payload.get('message') or payload.get('code')}")

    best = payload['routes'][0]
    coordinates = best['geometry']['coordinates']
    step = max(1, len(coordinates) // MAX_DISPLAY_POINTS)
    display = coordinates[:-1:step] + [coordinates[-1]]   # every Nth point, always ending at the finish
    route = {
        'coordinates': coordinates,
        'display_coordinates': [[round(lon, 5), round(lat, 5)] for lon, lat in display],
        'distance_miles': best['distance'] / 1609.344,   # OSRM gives metres; 1 mile = 1,609.344 m
        'duration_hours': best['duration'] / 3600,       # OSRM gives seconds
    }
    cache.set(cache_key, route, 60 * 60 * 24)  # 1 day
    return route, 1
