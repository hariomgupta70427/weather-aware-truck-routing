"""Unit-conversion and nearest-hour tests for the weather client."""

from datetime import datetime, timezone

from django.test import SimpleTestCase

from routing_api.services.errors import UpstreamError
from routing_api.services.weather import _PRECIP_TO_INCH, _WIND_TO_MPH, _convert, weather_at


class ConversionTests(SimpleTestCase):
    def test_snowfall_cm_to_inches(self):
        # The trap this guards: snowfall arriving in cm while the spec
        # tables are in inches/hour. 2.54 cm == 1 inch.
        self.assertEqual(_convert([2.54], "cm", _PRECIP_TO_INCH), [1.0])

    def test_rain_mm_to_inches(self):
        self.assertEqual(_convert([25.4], "mm", _PRECIP_TO_INCH), [1.0])

    def test_inch_passthrough_and_nulls(self):
        self.assertEqual(_convert([0.2, None], "inch", _PRECIP_TO_INCH), [0.2, 0])

    def test_wind_kmh_to_mph(self):
        converted = _convert([100], "km/h", _WIND_TO_MPH)
        self.assertAlmostEqual(converted[0], 62.1371, places=3)

    def test_unknown_unit_fails_loudly(self):
        with self.assertRaises(UpstreamError):
            _convert([1], "furlongs/fortnight", _WIND_TO_MPH)


class WeatherAtTests(SimpleTestCase):
    SERIES = {
        "times": ["2026-12-12T14:00", "2026-12-12T15:00", "2026-12-12T16:00"],
        "wind_mph": [10, 20, 30],
        "rain_in_hr": [0, 0.1, 0.2],
        "snow_in_hr": [0, 0, 0],
    }

    def test_nearest_hour(self):
        wx = weather_at(
            self.SERIES, datetime(2026, 12, 12, 15, 20, tzinfo=timezone.utc)
        )
        self.assertEqual(wx["wind_mph"], 20)
        self.assertFalse(wx["clamped"])

    def test_clamps_outside_window(self):
        wx = weather_at(
            self.SERIES, datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)
        )
        self.assertEqual(wx["wind_mph"], 30)
        self.assertTrue(wx["clamped"])


class MetNorwayFallbackTests(SimpleTestCase):
    """MET Norway payload normalization: units + rain/snow temperature split."""

    def _payload(self, temp_c, precip_mm, wind_ms=10):
        return {
            "properties": {
                "timeseries": [
                    {
                        "time": "2026-12-12T00:00:00Z",
                        "data": {
                            "instant": {
                                "details": {
                                    "wind_speed": wind_ms,
                                    "air_temperature": temp_c,
                                }
                            },
                            "next_1_hours": {
                                "details": {"precipitation_amount": precip_mm}
                            },
                        },
                    }
                ]
            }
        }

    def test_cold_precip_counts_as_snow(self):
        from datetime import date

        from routing_api.services.weather import _met_series_from_payload

        series = _met_series_from_payload(
            self._payload(temp_c=-2, precip_mm=2.54), date(2026, 12, 12), date(2026, 12, 12)
        )
        # 2.54 mm water at 10:1 == 1 inch of snow; wind 10 m/s == 22.37 mph.
        self.assertEqual(series["snow_in_hr"][0], 1.0)
        self.assertEqual(series["rain_in_hr"][0], 0.0)
        self.assertAlmostEqual(series["wind_mph"][0], 22.3694, places=3)
        self.assertEqual(series["source"], "met-norway")
        self.assertEqual(len(series["times"]), 24)

    def test_warm_precip_counts_as_rain(self):
        from datetime import date

        from routing_api.services.weather import _met_series_from_payload

        series = _met_series_from_payload(
            self._payload(temp_c=8, precip_mm=25.4), date(2026, 12, 12), date(2026, 12, 12)
        )
        self.assertEqual(series["rain_in_hr"][0], 1.0)
        self.assertEqual(series["snow_in_hr"][0], 0.0)
