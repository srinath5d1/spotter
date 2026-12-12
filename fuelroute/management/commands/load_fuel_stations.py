"""
python manage.py load_fuel_stations

Loads data/fuel-prices-for-be-assessment.csv into the FuelStation table, with coordinates.

- US stations only (the file also lists Canadian ones).
- A truck stop listed several times (same OPIS ID, different prices) keeps its lowest price.
- Addresses like "I-44, EXIT 283 & US-69" can't be geocoded, so each station is placed at its city:
  from data/us_places.csv (run `load_cities` to rebuild it), otherwise from data/geocode_cache.json,
  otherwise from Nominatim (1 request/second, then saved to the cache so reruns stay offline).
"""

import csv
import json
from collections import Counter
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from fuelroute.models import FuelStation
from fuelroute.services.geocoding import US_STATES, nominatim_search, normalize_place_name, us_places
from fuelroute.services.stations import all_stations


class Command(BaseCommand):
    help = 'Geocode the fuel-price CSV and load it into the FuelStation table.'

    def handle(self, *args, **options):
        data_dir = settings.DATA_DIR
        stations = {}
        with open(data_dir / 'fuel-prices-for-be-assessment.csv', newline='', encoding='utf-8-sig') as fh:
            for row in csv.DictReader(fh):
                opis_id, state = int(row['OPIS Truckstop ID']), row['State'].strip()
                price = Decimal(row['Retail Price'].strip())
                if state not in US_STATES or (opis_id in stations and stations[opis_id].retail_price <= price):
                    continue
                stations[opis_id] = FuelStation(
                    opis_id=opis_id, name=row['Truckstop Name'].strip(), address=row['Address'].strip(),
                    city=row['City'].strip(), state=state, retail_price=price,
                    rack_id=int(row['Rack ID']) if row['Rack ID'].strip().isdigit() else None,
                )

        cache_path = data_dir / 'geocode_cache.json'
        geocode_cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        located = []
        for station in stations.values():
            key = (normalize_place_name(station.city), station.state)
            place = us_places().get(key)
            if place:
                _name, station.latitude, station.longitude, station.geocode_source = place
            else:
                cache_key = '|'.join(key)
                if cache_key not in geocode_cache:
                    self.stdout.write(f'Looking up {station.city}, {station.state} on Nominatim')
                    state_name = US_STATES[station.state]
                    found = (nominatim_search({'city': station.city, 'state': state_name, 'country': 'United States'}, station.state)
                             or nominatim_search({'q': f'{station.city}, {state_name}'}, station.state))
                    geocode_cache[cache_key] = {'lat': round(found[0], 6), 'lon': round(found[1], 6), 'label': found[2]} if found else None
                    cache_path.write_text(json.dumps(geocode_cache, indent=1, sort_keys=True, ensure_ascii=False) + '\n')
                if not geocode_cache[cache_key]:
                    self.stdout.write(self.style.WARNING(f'Skipped {station.name}: {station.city}, {station.state} not found'))
                    continue
                station.latitude, station.longitude = geocode_cache[cache_key]['lat'], geocode_cache[cache_key]['lon']
                station.geocode_source = FuelStation.GeocodeSource.NOMINATIM
            located.append(station)

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(located, batch_size=1000)
        all_stations.cache_clear()  # a running server keeps its copy until restarted

        sources = Counter(station.geocode_source for station in located)
        self.stdout.write(self.style.SUCCESS(
            f'Loaded {len(located):,} of {len(stations):,} US stations '
            f'(located by: {", ".join(f"{source} {count:,}" for source, count in sorted(sources.items()))})'))
