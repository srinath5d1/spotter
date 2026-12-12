from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer
from .services import TripError
from .services.planner import plan_trip

# Suggested in the map page's Start/Finish boxes: the 100 largest US cities and the 50 state capitals.
# Any other place still works; these are just one click away.
MAJOR_CITIES = (
    'Albany, NY', 'Albuquerque, NM', 'Anaheim, CA', 'Anchorage, AK', 'Annapolis, MD', 'Arlington, TX',
    'Atlanta, GA', 'Augusta, ME', 'Aurora, CO', 'Austin, TX', 'Bakersfield, CA', 'Baltimore, MD',
    'Baton Rouge, LA', 'Bismarck, ND', 'Boise, ID', 'Boston, MA', 'Buffalo, NY', 'Carson City, NV',
    'Chandler, AZ', 'Charleston, WV', 'Charlotte, NC', 'Chesapeake, VA', 'Cheyenne, WY', 'Chicago, IL',
    'Chula Vista, CA', 'Cincinnati, OH', 'Cleveland, OH', 'Colorado Springs, CO', 'Columbia, SC',
    'Columbus, OH', 'Concord, NH', 'Corpus Christi, TX', 'Dallas, TX', 'Denver, CO', 'Des Moines, IA',
    'Detroit, MI', 'Dover, DE', 'Durham, NC', 'El Paso, TX', 'Fort Wayne, IN', 'Fort Worth, TX',
    'Frankfort, KY', 'Fremont, CA', 'Fresno, CA', 'Garland, TX', 'Gilbert, AZ', 'Glendale, AZ',
    'Greensboro, NC', 'Harrisburg, PA', 'Hartford, CT', 'Helena, MT', 'Henderson, NV', 'Honolulu, HI',
    'Houston, TX', 'Huntsville, AL', 'Indianapolis, IN', 'Irvine, CA', 'Irving, TX', 'Jackson, MS',
    'Jacksonville, FL', 'Jefferson City, MO', 'Jersey City, NJ', 'Juneau, AK', 'Kansas City, MO', 'Lansing, MI',
    'Laredo, TX', 'Las Vegas, NV', 'Lexington, KY', 'Lincoln, NE', 'Little Rock, AR', 'Long Beach, CA',
    'Los Angeles, CA', 'Louisville, KY', 'Lubbock, TX', 'Madison, WI', 'Memphis, TN', 'Mesa, AZ', 'Miami, FL',
    'Milwaukee, WI', 'Minneapolis, MN', 'Montgomery, AL', 'Montpelier, VT', 'Nashville, TN', 'New Orleans, LA',
    'New York, NY', 'Newark, NJ', 'Norfolk, VA', 'North Las Vegas, NV', 'Oakland, CA', 'Oklahoma City, OK',
    'Olympia, WA', 'Omaha, NE', 'Orlando, FL', 'Philadelphia, PA', 'Phoenix, AZ', 'Pierre, SD',
    'Pittsburgh, PA', 'Plano, TX', 'Port St. Lucie, FL', 'Portland, OR', 'Providence, RI', 'Raleigh, NC',
    'Reno, NV', 'Richmond, VA', 'Riverside, CA', 'Sacramento, CA', 'Salem, OR', 'Salt Lake City, UT',
    'San Antonio, TX', 'San Diego, CA', 'San Francisco, CA', 'San Jose, CA', 'Santa Ana, CA', 'Santa Fe, NM',
    'Scottsdale, AZ', 'Seattle, WA', 'Spokane, WA', 'Springfield, IL', 'St. Louis, MO', 'St. Paul, MN',
    'St. Petersburg, FL', 'Stockton, CA', 'Tallahassee, FL', 'Tampa, FL', 'Toledo, OH', 'Topeka, KS',
    'Trenton, NJ', 'Tucson, AZ', 'Tulsa, OK', 'Virginia Beach, VA', 'Washington, DC', 'Wichita, KS',
    'Winston-Salem, NC',
)


class RouteView(APIView):
    """
    Plan a trip between two locations in the USA: the route, the most cost-effective places to fuel
    up along it (500-mile range, 10 mpg, full tank at the start), the total fuel cost and a map link.

    GET  /api/route/?start=New York, NY&finish=Los Angeles, CA
    POST /api/route/  {"start": "New York, NY", "finish": "Los Angeles, CA"}
    """

    def get(self, request):
        return self.plan(request, request.query_params)

    def post(self, request):
        return self.plan(request, request.data)

    def plan(self, request, data):
        params = RouteRequestSerializer(data=data)
        params.is_valid(raise_exception=True)
        try:
            trip = plan_trip(**params.validated_data)
        except TripError as error:
            return Response({'error': {'code': error.code, 'message': error.message}}, status=error.status)
        map_query = {key: data[key] for key in ('start', 'finish', 'stop_cost') if key in data}
        map_url = request.build_absolute_uri(f"{reverse('fuelroute:route-map')}?{urlencode(map_query)}")
        return Response({'map_url': map_url, **trip})


@require_GET
def route_map(request):
    """
    The same trip on a map: /api/route/map/?start=...&finish=...[&stop_cost=...]
    It reuses the cached route, so it makes no extra routing call. Without parameters it shows the form.
    """
    query = {key: value for key, value in request.GET.items() if value}
    context = {'form': request.GET, 'default_stop_cost': f"{settings.STOP_COST_DOLLARS:g}", 'cities': MAJOR_CITIES}
    status = 200
    if query:
        params = RouteRequestSerializer(data=query)
        try:
            if not params.is_valid():
                raise TripError(400, 'invalid_request', ' '.join(
                    f'{field}: {" ".join(problems)}' for field, problems in params.errors.items()))
            context['plan'] = plan_trip(**params.validated_data)
            hours, minutes = divmod(round(context['plan']['summary']['duration_hours'] * 60), 60)
            context['duration_text'] = f'{hours} h {minutes:02d} min'
            context['api_url'] = f"{reverse('fuelroute:route')}?{urlencode(query)}"
        except TripError as error:
            context['error'], status = error, error.status
    return render(request, 'fuelroute/map.html', context, status=status)
