from django.db import models


class FuelStation(models.Model):
    """A truck stop from the provided fuel-price file, with coordinates added by `load_fuel_stations`."""

    class GeocodeSource(models.TextChoices):
        PLACE = 'place', 'Census place (city/town centroid)'
        COUNTY_SUBDIVISION = 'county_subdivision', 'Census county subdivision centroid'
        NOMINATIM = 'nominatim', 'OpenStreetMap Nominatim'

    opis_id = models.PositiveIntegerField('OPIS truckstop ID', unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField(null=True, blank=True)
    retail_price = models.DecimalField('retail price ($/gal)', max_digits=10, decimal_places=8)
    latitude = models.FloatField()
    longitude = models.FloatField()
    geocode_source = models.CharField(max_length=20, choices=GeocodeSource.choices)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(retail_price__gt=0), name='fuelstation_price_positive'),
        ]

    def __str__(self):
        return f'{self.name} ({self.city}, {self.state}) ${self.retail_price:.3f}'
