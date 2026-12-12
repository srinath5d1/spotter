"""
Start/finish text -> coordinates, with as few network calls as possible:

  "40.7128,-74.0060"              parsed, no network
  "Dallas, TX" / "Reno, Nevada"   data/us_places.csv (built by `manage.py load_cities`), no network
  anything else                   OpenStreetMap Nominatim, cached for 30 days
"""

import csv
import functools
import hashlib
import threading
import time
import unicodedata

import requests
from django.conf import settings
from django.core.cache import cache

from . import TripError

US_STATES = {
    'AL': 'Alabama', 'AK': 'Alaska', 'AZ': 'Arizona', 'AR': 'Arkansas', 'CA': 'California',
    'CO': 'Colorado', 'CT': 'Connecticut', 'DE': 'Delaware', 'DC': 'District of Columbia',
    'FL': 'Florida', 'GA': 'Georgia', 'HI': 'Hawaii', 'ID': 'Idaho', 'IL': 'Illinois',
    'IN': 'Indiana', 'IA': 'Iowa', 'KS': 'Kansas', 'KY': 'Kentucky', 'LA': 'Louisiana',
    'ME': 'Maine', 'MD': 'Maryland', 'MA': 'Massachusetts', 'MI': 'Michigan', 'MN': 'Minnesota',
    'MS': 'Mississippi', 'MO': 'Missouri', 'MT': 'Montana', 'NE': 'Nebraska', 'NV': 'Nevada',
    'NH': 'New Hampshire', 'NJ': 'New Jersey', 'NM': 'New Mexico', 'NY': 'New York',
    'NC': 'North Carolina', 'ND': 'North Dakota', 'OH': 'Ohio', 'OK': 'Oklahoma', 'OR': 'Oregon',
    'PA': 'Pennsylvania', 'RI': 'Rhode Island', 'SC': 'South Carolina', 'SD': 'South Dakota',
    'TN': 'Tennessee', 'TX': 'Texas', 'UT': 'Utah', 'VT': 'Vermont', 'VA': 'Virginia',
    'WA': 'Washington', 'WV': 'West Virginia', 'WI': 'Wisconsin', 'WY': 'Wyoming',
}
STATE_BY_NAME = {name.lower(): code for code, name in US_STATES.items()}

COUNTRY_NAMES = {'usa', 'us', 'u.s.a.', 'u.s.', 'united states', 'united states of america'}


ABBREVIATIONS = {'saint': 'st', 'sainte': 'ste', 'ft': 'fort', 'mt': 'mount'}


def normalize_place_name(name: str) -> str:
    """
    Lookup key for a place name: lowercase, plain letters and digits only, common abbreviations unified.
    "St. Louis" / "Saint Louis" -> "stlouis", "De Forest" / "DeForest" -> "deforest", "Cañon City" -> "canoncity".
    """
    # NFKD splits "ñ" into "n" + a separate accent mark, which the ASCII filter below then drops.
    words = unicodedata.normalize('NFKD', name.lower()).replace('.', ' ').split()
    return ''.join(ch for word in words for ch in ABBREVIATIONS.get(word, word) if ch.isascii() and ch.isalnum())


@functools.cache
def us_places() -> dict:
    """(normalized name, state) -> (name, lat, lon, source), read once from data/us_places.csv."""
    with open(settings.DATA_DIR / 'us_places.csv', newline='', encoding='utf-8') as fh:
        return {(normalize_place_name(row['name']), row['state']): (row['name'], float(row['lat']), float(row['lon']), row['source'])
                for row in csv.DictReader(fh)}


_nominatim_lock = threading.Lock()
_nominatim_last_request = 0.0


def nominatim_search(params: dict, state: str | None = None) -> tuple[float, float, str] | None:
    """
    One Nominatim search, at most one per second as its usage policy asks.
    Returns (lat, lon, label) of the first US result (in `state`, if given), or None.
    """
    global _nominatim_last_request
    with _nominatim_lock:
        time.sleep(max(0.0, _nominatim_last_request + 1.1 - time.monotonic()))
        try:
            response = requests.get(
                f"{settings.NOMINATIM_BASE_URL.rstrip('/')}/search",
                params={'format': 'jsonv2', 'addressdetails': 1, 'countrycodes': 'us', 'limit': 5, **params},
                # Nominatim answers 403 to the stock "python-requests" User-Agent; apps must name themselves.
                headers={'User-Agent': 'fuel-route-planner/1.0 (Django take-home assessment)'},
                timeout=15,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise TripError(502, 'upstream_error', f'The geocoding service (Nominatim) failed: {exc}') from exc
        finally:
            _nominatim_last_request = time.monotonic()

    for hit in response.json():
        address = hit.get('address', {})
        if address.get('country_code') == 'us' and (state is None or address.get('ISO3166-2-lvl4') == f'US-{state}'):
            return float(hit['lat']), float(hit['lon']), hit.get('display_name', '')
    return None


def resolve_location(text: str) -> tuple[dict, int]:
    """Returns ({query, label, lat, lon, source}, number of external API calls made)."""
    query = text.strip()
    parts = [part.strip() for part in query.split(',')]

    # "40.7128,-74.0060": two numbers. Anything else raises ValueError and is handled as a place name below.
    try:
        lat, lon = map(float, parts)
        # A rough check: inside the box around the contiguous US, Alaska or Hawaii.
        in_usa = ((24.3 <= lat <= 49.5 and -125.0 <= lon <= -66.8)
                  or (51.0 <= lat <= 71.6 and -180.0 <= lon <= -129.9)
                  or (18.8 <= lat <= 22.4 and -160.4 <= lon <= -154.6))
        if not in_usa:
            raise TripError(400, 'invalid_location', f'"{query}" is not in the USA. Coordinates must be "latitude,longitude".')
        return {'query': query, 'label': f'{lat:.5f}, {lon:.5f}', 'lat': lat, 'lon': lon, 'source': 'coordinates'}, 0
    except ValueError:
        pass

    # "City, ST" or "City, State". A trailing "USA" and a ZIP code are ignored: "Dallas, TX 75201, USA".
    if len(parts) > 2 and parts[-1].lower() in COUNTRY_NAMES:
        parts.pop()
    city = parts[0] if len(parts) == 2 else ''
    region = parts[-1].split() if len(parts) == 2 else []
    while region and (region[-1].lower() in COUNTRY_NAMES or region[-1].replace('-', '').isdigit()):
        region.pop()
    region = ' '.join(region).rstrip('.')
    state = region.upper() if region.upper() in US_STATES else STATE_BY_NAME.get(region.lower())
    if city and not state and len(region) == 2 and region.isalpha():
        raise TripError(400, 'invalid_location', f'"{region.upper()}" is not a US state code. Only locations in the USA are supported.')
    is_city = bool(city and state) and not any(ch.isdigit() for ch in city)
    if is_city:
        place = us_places().get((normalize_place_name(city), state))
        if place:
            name, lat, lon, source = place
            return {'query': query, 'label': f'{name}, {state}', 'lat': lat, 'lon': lon, 'source': source}, 0

    cache_key = 'geocode:' + hashlib.sha1(query.lower().encode()).hexdigest()
    location = cache.get(cache_key)
    if location:
        return {**location, 'query': query}, 0
    params = {'city': city, 'state': US_STATES[state], 'country': 'United States'} if is_city else {'q': query}
    found = nominatim_search(params, state if is_city else None)
    if not found:   # nominatim_search only returns US results
        raise TripError(400, 'invalid_location',
                        f'Could not find "{query}" in the USA. Try "City, ST" (e.g. "Dallas, TX") or "latitude,longitude".')
    location = {'query': query, 'label': found[2], 'lat': found[0], 'lon': found[1], 'source': 'nominatim'}
    cache.set(cache_key, location, 60 * 60 * 24 * 30)  # 30 days
    return location, 1
