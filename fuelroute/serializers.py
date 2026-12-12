from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(
        max_length=200,
        help_text='Start in the USA: "City, ST" (e.g. "New York, NY"), "latitude,longitude", or an address.',
    )
    finish = serializers.CharField(max_length=200, help_text='Finish in the USA, same formats as start.')
    stop_cost = serializers.FloatField(
        required=False,
        min_value=0,
        max_value=1000,
        help_text='Dollars charged per fuel stop when choosing stations, so the plan skips stops that '
                  'save only cents (default 10). 0 = the cheapest fuel regardless of the number of stops.',
    )
