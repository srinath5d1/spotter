"""
python manage.py load_cities

Builds data/us_places.csv (name, state, lat, lon, source): the offline table that turns "City, ST" into
coordinates, for placing fuel stations and for the API's start/finish without a network call.

Source: US Census Gazetteer files (public domain): places (cities, towns, villages, CDPs), then
county subdivisions (townships, New England towns) for names the places file doesn't have.
"""

import csv
import io
import zipfile
from collections import Counter

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from fuelroute.services.geocoding import US_STATES, normalize_place_name

GAZETTEER = 'https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2025_Gazetteer/2025_Gaz_{}_national.zip'


class Command(BaseCommand):
    help = 'Download the US Census Gazetteer files and build data/us_places.csv.'

    def handle(self, *args, **options):
        rows, seen = [], set()
        for source, layer in [('place', 'place'), ('county_subdivision', 'cousubs')]:
            response = requests.get(GAZETTEER.format(layer), timeout=60)
            response.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                text = archive.read(archive.namelist()[0]).decode('utf-8')

            census_rows = list(csv.DictReader(io.StringIO(text), delimiter='|'))
            repeats = Counter((row['NAME'], row['USPS']) for row in census_rows)

            # Towns and cities first, then unincorporated areas, so "Lake Butler, FL" is the city in
            # Union County and not the same-named area near Orlando. Census marks towns with FUNCSTAT "A".
            towns = [row for row in census_rows if row['FUNCSTAT'] == 'A']
            others = [row for row in census_rows if row['FUNCSTAT'] != 'A']
            for row in towns + others:
                # A township name used more than once in a state (Ohio has 20+ "Washington township"s)
                # can't be placed from its name alone; stations there fall back to Nominatim.
                if source == 'county_subdivision' and repeats[row['NAME'], row['USPS']] > 1:
                    continue
                # Census ends every name with its type, in lowercase or as CDP/CCD: "Dodge City city",
                # "Abanda CDP", "Nashville-Davidson metropolitan government (balance)". Drop those words.
                words = row['NAME'].split()
                while words and (words[-1].islower() or words[-1] in ('CDP', 'CCD')):
                    words.pop()
                name = ' '.join(words)
                key = (normalize_place_name(name), row['USPS'])     # the key lookups use
                if row['USPS'] in US_STATES and key not in seen:     # first one wins: places before townships
                    seen.add(key)
                    rows.append({'name': name, 'state': row['USPS'], 'lat': row['INTPTLAT'],
                                 'lon': row['INTPTLONG'], 'source': source})

        path = settings.DATA_DIR / 'us_places.csv'
        with open(path, 'w', newline='', encoding='utf-8') as fh:
            writer = csv.DictWriter(fh, fieldnames=['name', 'state', 'lat', 'lon', 'source'])
            writer.writeheader()
            writer.writerows(rows)
        self.stdout.write(self.style.SUCCESS(f'Wrote {len(rows):,} places to {path}'))
