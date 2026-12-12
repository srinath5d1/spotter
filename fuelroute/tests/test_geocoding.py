from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase

from fuelroute.services import TripError
from fuelroute.services.geocoding import resolve_location


def fake_nominatim(params, state=None):
    """Stands in for nominatim_search: knows Breezewood, PA and the White House only."""
    if params.get('city') == 'Breezewood':
        return 40.0, -78.24, 'Breezewood, Bedford County, Pennsylvania'
    if 'Pennsylvania' in params.get('q', ''):
        return 38.8977, -77.0365, 'White House, Washington, DC'
    return None


@mock.patch('fuelroute.services.geocoding.nominatim_search', side_effect=fake_nominatim)
class ResolveLocationTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_coordinates(self, nominatim):
        location, calls = resolve_location(' 40.7128, -74.0060 ')
        self.assertEqual((location['lat'], location['lon'], location['source'], calls), (40.7128, -74.006, 'coordinates', 0))
        with self.assertRaisesMessage(TripError, 'not in the USA'):
            resolve_location('51.5074,-0.1278')  # London

    def test_city_and_state_resolve_offline(self, nominatim):
        for text in ['Dallas, TX', 'dallas, tx', 'Dallas, Texas', 'Dallas, TX 75201', 'Dallas, TX, USA']:
            with self.subTest(text=text):
                location, calls = resolve_location(text)
                self.assertEqual((location['label'], location['source'], calls), ('Dallas, TX', 'place', 0))
                self.assertAlmostEqual(location['lat'], 32.79, delta=0.1)
        nominatim.assert_not_called()

    def test_name_variants(self, nominatim):
        self.assertEqual(resolve_location('Saint Louis, MO')[0]['label'], 'St. Louis, MO')
        self.assertEqual(resolve_location('Ft Wayne, IN')[0]['label'], 'Fort Wayne, IN')
        self.assertEqual(resolve_location('Canon City, CO')[0]['label'], 'Cañon City, CO')

    def test_non_us_region_code_is_rejected_without_network(self, nominatim):
        with self.assertRaisesMessage(TripError, '"ON" is not a US state code'):
            resolve_location('Toronto, ON')
        nominatim.assert_not_called()

    def test_small_place_uses_nominatim_once_then_cache(self, nominatim):
        location, calls = resolve_location('Breezewood, PA')
        self.assertEqual((location['source'], calls), ('nominatim', 1))
        self.assertEqual(nominatim.call_args.args, ({'city': 'Breezewood', 'state': 'Pennsylvania', 'country': 'United States'}, 'PA'))
        again, calls = resolve_location('Breezewood, PA')
        self.assertEqual(((again['lat'], again['lon']), calls), ((location['lat'], location['lon']), 0))
        self.assertEqual(nominatim.call_count, 1)

    def test_street_address_uses_free_form_search(self, nominatim):
        location, calls = resolve_location('1600 Pennsylvania Ave NW, Washington, DC 20500')
        self.assertEqual((location['source'], calls), ('nominatim', 1))
        self.assertIn('q', nominatim.call_args.args[0])

    def test_unknown_place(self, nominatim):
        with self.assertRaisesMessage(TripError, 'Could not find'):
            resolve_location('Nowhereville, KS')
