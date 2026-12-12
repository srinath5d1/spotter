"""
URL configuration for config project.

    /api/...   the fuel route API (fuelroute/urls.py)
    /admin/    Django admin (browse the loaded fuel stations)
"""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('fuelroute.urls')),
]
