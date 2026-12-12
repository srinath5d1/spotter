# Fuel Route Planner API

A Django 6.1 API that takes a start and a finish in the USA and returns the driving route, the most
cost-effective places to fuel up along it, and the total fuel cost. The vehicle has a 500-mile range
and gets 10 mpg. Prices come from the provided `fuel-prices-for-be-assessment.csv`.

- **One routing call per request.** The free [OSRM](https://project-osrm.org/) server is called
  once. Start and finish given as "City, ST" are resolved offline. A repeated trip comes from the
  cache and makes no call.
- **Fast.** Our own processing takes about 15 ms. Almost all of a first request's time is the
  routing call (1.2–1.7 s for New York → Los Angeles), and a repeat request takes about 15 ms. The
  first request after startup also loads the city table and the stations into memory (about 0.2 s).
- **Returns a map:** the route as GeoJSON, plus `map_url`, an interactive map page
  (Leaflet + OpenStreetMap).

![New York → Los Angeles: 6 fuel stops, $705.66](docs/map-new-york-los-angeles.jpg)

## Quick start

Requires Python 3.12 or newer.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_stations   # loads 6,626 geocoded stations in under a second, offline
python manage.py runserver
```

Then open <http://127.0.0.1:8000/api/route/map/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA>,
or import [`postman/FuelRoute.postman_collection.json`](postman/FuelRoute.postman_collection.json)
into Postman. It has 13 requests: trips, the map page and every error case, with tests and a
**Visualize** tab that draws the route. Its `baseUrl` variable defaults to `http://127.0.0.1:8000`.

```bash
python manage.py test   # 33 tests, about 0.2 s; OSRM and Nominatim are mocked
```

## API

### `GET /api/route/?start=…&finish=…` or `POST /api/route/`

```json
{"start": "New York, NY", "finish": "Los Angeles, CA"}
```

| Parameter | Required | Description |
|---|---|---|
| `start`, `finish` | yes | `"City, ST"` or `"City, State"` (offline), `"lat,lon"` (offline), or a street address (Nominatim, cached). USA only. |
| `stop_cost` | no | Dollars charged per fuel stop when choosing stations (default `10`). See [How it works](#how-it-works). `0` gives the purely cheapest plan. |

Response (one stop shown, route coordinates trimmed):

```json
{
  "map_url": "http://127.0.0.1:8000/api/route/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA",
  "start":  {"query": "New York, NY", "label": "New York, NY", "lat": 40.662712, "lon": -73.938677, "source": "place"},
  "finish": {"query": "Los Angeles, CA", "label": "Los Angeles, CA", "lat": 34.019394, "lon": -118.410825, "source": "place"},
  "summary": {
    "distance_miles": 2810.5, "duration_hours": 50.26,
    "total_fuel_cost": 705.66, "num_stops": 6,
    "gallons_purchased": 231.05, "average_price_per_gallon": 3.054,
    "fuel_used_gallons": 281.05, "fuel_left_gallons": 0.0
  },
  "fuel_stops": [
    {
      "stop": 1, "opis_id": 72445, "name": "SHEETZ #639", "address": "I-80 Exit 223",
      "city": "Youngstown", "state": "OH", "lat": 41.099095, "lon": -80.645902,
      "price_per_gallon": 3.059, "mile_marker": 396.1, "off_route_miles": 3.8,
      "fuel_on_arrival_gallons": 10.39, "gallons": 35.71, "cost": 109.22
    }
  ],
  "assumptions": {"range_miles": 500.0, "mpg": 10.0, "start_tank": "full", "stop_cost_dollars": 10.0, "corridor_miles": 10.0},
  "route": {"type": "LineString", "coordinates": [[-73.93872, 40.6631], "…"]},
  "meta": {"external_api_calls": 1, "stations_considered": 460, "routing_ms": 1722.5, "total_ms": 1761.5}
}
```

- `total_fuel_cost` is the money spent at the stops, and equals the sum of `fuel_stops[].cost`.
- `route` has at most about 3,000 points: every Nth point of OSRM's road line.

**Errors.** A missing or invalid parameter returns 400 in Django REST framework's format, for
example `{"finish": ["This field is required."]}`. Every other error has the shape
`{"error": {"code", "message"}}`:

| HTTP | `code` | When |
|---|---|---|
| 400 | `invalid_location` | Unknown place, or not in the USA (e.g. `Toronto, ON`) |
| 422 | `no_fuel_in_range` | A stretch longer than 500 miles has no station (the message gives the miles) |
| 422 | `no_route` | No drivable route (e.g. to Honolulu) |
| 502 / 504 | `upstream_error` / `upstream_timeout` | The routing or geocoding service failed or timed out |

### `GET /api/route/map/?start=…&finish=…[&stop_cost=…]`

An HTML page showing the route, numbered fuel stops (click for price, gallons and cost) and a summary.
It reuses the cached route, so opening it after the API call makes no external request. Without
parameters it shows a form. As you type in its Start and Finish boxes, they suggest about 130 major US
cities (the 100 largest and the state capitals); any other place, address or coordinates still works.

## How it works

`fuelroute/services/planner.py` runs one request through four steps:

1. **Resolve start and finish** (`geocoding.py`). `"lat,lon"` and `"City, ST"` are resolved with no
   network call, using `data/us_places.csv`: about 45,500 US places from the Census Gazetteer.
   Anything else goes to Nominatim and is cached for 30 days.
2. **Route** (`routing.py`). One OSRM request returns the full road line, which is cached for a day.
3. **Stations along the route** (`stations.py`).
   - All stations are held in memory, loaded from the database on first use.
   - The road's points from OSRM (at most a few miles apart) are indexed with a `scipy` KD-tree.
   - Every station within 10 miles of the road is kept, with its mile marker. This takes about 6 ms.
4. **Fuel plan** (`optimizer.py`).
   - **The catch:** the purely cheapest plan for New York → Los Angeles has 15 stops, some buying
     about 1 gallon to save a fraction of a cent.
   - **Choosing stops:** a dynamic program over (station, miles of fuel) picks the stations that
     minimize fuel cost **plus $10 per stop**, which stands in for the driver's time. The result is
     6 stops for $705.66, which is $7.04 (1%) more than the 15-stop plan.
   - **Exact amounts:** a greedy method that is provably optimal for a fixed set of stations. If a
     cheaper station is within range, buy just enough to reach it. Otherwise fill up and go to the
     cheapest station in range.
   - **Tests:** the result is checked against a brute-force optimum on 1,000 random routes.

**Station coordinates are computed once, offline.** The CSV has no coordinates, and addresses like
`I-44, EXIT 283 & US-69` can't be geocoded reliably. So `load_fuel_stations` places each station at
its city:
- 97% are matched in `data/us_places.csv`.
- The other 206 stations, in 143 cities, were looked up once with Nominatim. Most are small towns;
  a few are cities like Nashville and Boise, whose Census names differ ("Nashville-Davidson",
  "Boise City"). The answers are saved in `data/geocode_cache.json`.

### Assumptions

- The truck **starts with a full tank** (500 miles of range) and arrives nearly empty.
  `total_fuel_cost` is what's spent at stops, so trips under 500 miles cost $0 and need no stop.
  `fuel_used_gallons` shows the fuel the trip burns either way.
- **Stations are placed at their city's center**, so a station counts as "on the route" if it is
  within 10 miles of the road. The fuel used to drive off the route to a station isn't counted.
- **Duplicate station IDs** (the same truck stop listed with several prices) keep the lowest price.
  The 620 Canadian rows are skipped.
- The price list has only 16 stations in California, so routes into California fill up in Nevada
  or Arizona.

## Data commands

| Command | What it does |
|---|---|
| `python manage.py load_fuel_stations` | Reads the fuel CSV, keeps US stations only and merges duplicates. It then places each station at its city (Census table first, then the Nominatim cache, then Nominatim) and replaces the `FuelStation` table. |
| `python manage.py load_cities` | Rebuilds `data/us_places.csv` from the Census Gazetteer (places and county subdivisions, about 3 s). The file is already in the repo. |

After reloading stations, restart the server: it keeps the stations in memory.

## Configuration

| Environment variable | Default |
|---|---|
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | development values |
| `VEHICLE_RANGE_MILES`, `VEHICLE_MPG` | `500`, `10` |
| `STOP_COST_DOLLARS` | `10` (`0` = purely cheapest) |
| `ROUTE_CORRIDOR_MILES` | `10` |
| `OSRM_BASE_URL`, `NOMINATIM_BASE_URL` | public OSRM and Nominatim servers |

Routes and geocodes are kept in Django's default in-memory cache. Set `CACHES` to Redis to share
them between processes.

## Project layout

```
config/                  Django settings and URLs
fuelroute/
  models.py              FuelStation
  views.py               JSON endpoint and map page
  services/
    planner.py           one request, end to end
    geocoding.py         start/finish -> coordinates (offline table, Nominatim fallback)
    routing.py           OSRM (1 call, cached)
    stations.py          stations near the route (KD-tree)
    optimizer.py         where to stop and how much to buy
    __init__.py          TripError: every planning error, with its HTTP status
  management/commands/   load_cities, load_fuel_stations
  templates/fuelroute/   map.html (Leaflet)
  tests/                 optimizer (incl. brute force), stations, geocoding, API
data/                    fuel CSV (provided), us_places.csv, geocode_cache.json
postman/                 Postman collection
```

## Data sources

- Routing: [OSRM](https://project-osrm.org/) public demo server, used within its fair-use policy.
- Geocoding fallback: [Nominatim](https://nominatim.org/), at most 1 request per second, cached.
- Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.
- Places: [US Census Gazetteer files](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html) (public domain).
- Map library: [Leaflet](https://leafletjs.com/) 1.9.4.
