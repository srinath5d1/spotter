"""Fuel stations near a route, found with a KD-tree in a few milliseconds."""

import functools

import numpy as np
from scipy.spatial import cKDTree

from fuelroute.models import FuelStation

EARTH_RADIUS_MILES = 3958.76


def unit_vectors(lat, lon) -> np.ndarray:
    """Points on the unit sphere, so straight-line (chord) distance grows with distance on the ground."""
    lat, lon = np.radians(lat), np.radians(lon)
    return np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))


@functools.cache
def all_stations() -> tuple[list, np.ndarray]:
    """
    Every station as a dict plus its unit vector, loaded from the database once per process.
    After `load_fuel_stations`, restart the server (or call all_stations.cache_clear()).
    """
    rows = [
        {'opis_id': opis_id, 'name': name, 'address': address, 'city': city, 'state': state,
         'price': float(price), 'lat': lat, 'lon': lon}
        for opis_id, name, address, city, state, price, lat, lon in FuelStation.objects.values_list(
            'opis_id', 'name', 'address', 'city', 'state', 'retail_price', 'latitude', 'longitude')
    ]
    return rows, unit_vectors([r['lat'] for r in rows], [r['lon'] for r in rows])


def stations_along_route(coordinates: list, total_miles: float, corridor_miles: float) -> list[dict]:
    """
    Stations within `corridor_miles` of the route ([[lon, lat], ...]), sorted by `mile` (distance
    from the start along the route, scaled to the router's `total_miles`), with `off_route_miles`.
    """
    rows, station_xyz = all_stations()
    line = np.asarray(coordinates, dtype=float)
    if not rows or len(line) < 2:
        return []

    # Distance from the start to every route point (haversine). OSRM's points are at most a few miles
    # apart, so measuring against them is accurate to a couple of miles.
    lat, lon = np.radians(line[:, 1]), np.radians(line[:, 0])
    a = np.sin(np.diff(lat) / 2) ** 2 + np.cos(lat[:-1]) * np.cos(lat[1:]) * np.sin(np.diff(lon) / 2) ** 2
    along = np.concatenate(([0.0], np.cumsum(2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0, 1))))))
    if along[-1] == 0:
        return []

    # Nearest route point for every station; stations further than the corridor come back as inf.
    # Close up, the straight-line distance between unit-sphere points is just miles / Earth's radius.
    chords, nearest = cKDTree(unit_vectors(line[:, 1], line[:, 0])).query(
        station_xyz, distance_upper_bound=corridor_miles / EARTH_RADIUS_MILES)
    scale = total_miles / along[-1]   # so the last point is exactly the router's distance
    found = [
        {**rows[i], 'mile': float(along[nearest[i]] * scale), 'off_route_miles': float(chords[i] * EARTH_RADIUS_MILES)}
        for i in np.flatnonzero(np.isfinite(chords))
    ]
    return sorted(found, key=lambda s: (s['mile'], s['price']))
