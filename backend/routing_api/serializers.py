"""Request validation for the routing API."""

from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

# Open-Meteo's free forecast window: roughly the past week to ~16 days out.
# Outside that there is no weather to classify, so reject clearly instead
# of silently classifying stale/clamped data.
MAX_PAST = timedelta(days=7)
MAX_FUTURE = timedelta(days=15)


class PlaceSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lng = serializers.FloatField(min_value=-180, max_value=180)
    label = serializers.CharField(required=False, allow_blank=True, default="")


class DepartureMixin(serializers.Serializer):
    departure_iso = serializers.DateTimeField()
    load_weight_lb = serializers.FloatField(min_value=0, max_value=200_000)

    def validate_departure_iso(self, value):
        now = timezone.now()
        if value < now - MAX_PAST:
            raise serializers.ValidationError(
                "Departure is too far in the past for forecast weather "
                "(last 7 days to next 15 days are supported)."
            )
        if value > now + MAX_FUTURE:
            raise serializers.ValidationError(
                "Departure is beyond the 15-day weather forecast window."
            )
        return value


class RouteRequestSerializer(DepartureMixin):
    origin = PlaceSerializer()
    destination = PlaceSerializer()
    sample_interval_miles = serializers.ChoiceField(choices=[10, 25, 50])


class HeatmapRequestSerializer(DepartureMixin):
    # Route geometry as [lng, lat] pairs (GeoJSON order), as returned by
    # /api/routes, so the frontend can pass the selected route straight back.
    geometry = serializers.ListField(
        child=serializers.ListField(
            child=serializers.FloatField(), min_length=2, max_length=2
        ),
        min_length=2,
        max_length=20000,
    )
