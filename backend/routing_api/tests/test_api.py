"""API wiring tests with upstream services mocked out."""

from datetime import timedelta
from unittest.mock import patch

from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from routing_api.tests.test_planner import straight_route


def fake_series(coords, start, end):
    """Calm weather for every coordinate, covering the requested dates."""
    days = (end - start).days + 1
    times = [
        f"{start + timedelta(days=d)}T{h:02d}:00"
        for d in range(days)
        for h in range(24)
    ]
    return [
        {
            "times": times,
            "wind_mph": [10.0] * len(times),
            "rain_in_hr": [0.0] * len(times),
            "snow_in_hr": [0.0] * len(times),
        }
        for _ in coords
    ]


class RoutesApiTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.payload = {
            "origin": {"lat": 41.8781, "lng": -87.6298, "label": "Chicago"},
            "destination": {"lat": 39.7392, "lng": -104.9903, "label": "Denver"},
            "departure_iso": (timezone.now() + timedelta(hours=2)).isoformat(),
            "load_weight_lb": 32000,
            "sample_interval_miles": 25,
        }

    @patch("routing_api.services.planner.fetch_hourly_series", side_effect=fake_series)
    @patch("routing_api.views.get_routes")
    def test_routes_happy_path(self, mock_routes, _mock_weather):
        mock_routes.return_value = [straight_route(100, 2), straight_route(110, 2.2)]
        response = self.client.post("/api/routes", self.payload, format="json")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["route_count"], 2)
        self.assertIn("recommended_route_index", body)
        self.assertTrue(body["recommendation_reasons"])
        route = body["routes"][0]
        self.assertEqual(route["checkpoints"][0]["risk"], "Low")
        self.assertIn("eta_iso", route["checkpoints"][0])
        self.assertIn("severe_miles", route["summary"])

    def test_invalid_interval_rejected(self):
        response = self.client.post(
            "/api/routes",
            {**self.payload, "sample_interval_miles": 17},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_departure_beyond_forecast_rejected(self):
        response = self.client.post(
            "/api/routes",
            {
                **self.payload,
                "departure_iso": (timezone.now() + timedelta(days=60)).isoformat(),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_health(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)

    def test_geocode_short_query(self):
        response = self.client.get("/api/geocode", {"q": "ab"})
        self.assertEqual(response.json(), {"results": []})
