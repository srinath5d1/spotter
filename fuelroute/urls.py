from django.urls import path

from .views import RouteView, route_map

app_name = 'fuelroute'

urlpatterns = [
    path('route/', RouteView.as_view(), name='route'),
    path('route/map/', route_map, name='route-map'),
]
