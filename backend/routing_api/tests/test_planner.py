"""Tests for checkpoint sampling, summaries, recommendation, heatmap grid."""

from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from routing_api.services.planner import (
    corridor_points,
    recommendation_reasons,
    sample_checkpoints,
    summarize,
)

DEPARTURE = datetime(2026, 12, 12, 14, 0, tzinfo=timezone.utc)


def straight_route(miles: float, hours: float) -> dict:
    """Synthetic OSRM route heading east, one vertex per ~10 miles."""
    segments = max(1, round(miles / 10))
    coords = [[-100 + i * 0.15, 40.0] for i in range(segments + 1)]
    return {
        "geometry": {"coordinates": coords},
        "distance": miles * 1609.344,
        "duration": hours * 3600,
        "legs": [
            {
                "annotation": {
                    "distance": [miles * 1609.344 / segments] * segments,
                    "duration": [hours * 3600 / segments] * segments,
                }
            }
        ],
    }


class SamplingTests(SimpleTestCase):
    def test_checkpoints_every_interval_plus_destination(self):
        checkpoints, total, duration = sample_checkpoints(
            straight_route(100, 2), 25, DEPARTURE
        )
        self.assertAlmostEqual(total, 100, places=1)
        self.assertEqual(duration, 7200)
        miles = [cp["miles_from_start"] for cp in checkpoints]
        self.assertEqual(miles, [0, 25, 50, 75, 100])

    def test_segment_miles_sum_to_route_distance(self):
        checkpoints, total, _ = sample_checkpoints(
            straight_route(137, 3), 25, DEPARTURE
        )
        self.assertAlmostEqual(
            sum(cp["segment_miles"] for cp in checkpoints), total, places=1
        )
        # Destination checkpoint carries no attributed miles.
        self.assertEqual(checkpoints[-1]["segment_miles"], 0)

    def test_eta_uses_segment_speeds_not_average(self):
        # First half slow (city), second half fast (highway).
        route = straight_route(100, 2)
        annotation = route["legs"][0]["annotation"]
        n = len(annotation["duration"])
        annotation["duration"] = [5400 / (n // 2)] * (n // 2) + [1800 / (n - n // 2)] * (
            n - n // 2
        )
        checkpoints, _, _ = sample_checkpoints(route, 50, DEPARTURE)
        midpoint = checkpoints[1]
        self.assertEqual(midpoint["miles_from_start"], 50)
        # Half the distance takes 1.5h of the 2h trip, not 1h.
        self.assertEqual(midpoint["eta"], DEPARTURE + timedelta(minutes=90))

    def test_interval_larger_than_route(self):
        checkpoints, _, _ = sample_checkpoints(straight_route(30, 1), 50, DEPARTURE)
        self.assertEqual([cp["miles_from_start"] for cp in checkpoints], [0, 30])


class SummaryTests(SimpleTestCase):
    def test_risk_miles_and_weighted_average(self):
        checkpoints = [
            {"risk": "Low", "segment_miles": 50},
            {"risk": "High", "segment_miles": 25},
            {"risk": "Severe", "segment_miles": 25},
            {"risk": "No Travel", "segment_miles": 0},
        ]
        summary = summarize(checkpoints, 7200)
        self.assertEqual(summary["low_miles"], 50)
        self.assertEqual(summary["high_miles"], 25)
        self.assertEqual(summary["severe_miles"], 25)
        self.assertEqual(summary["no_travel_miles"], 0)
        # (0*50 + 2*25 + 3*25) / 100 = 1.25
        self.assertEqual(summary["avg_risk_score"], 1.25)


def summary(no_travel=0, severe=0, high=0, avg=0.5, seconds=36000):
    return {
        "no_travel_miles": no_travel,
        "severe_miles": severe,
        "high_miles": high,
        "moderate_miles": 0,
        "low_miles": 0,
        "avg_risk_score": avg,
        "travel_time_seconds": seconds,
    }


class RecommendationTests(SimpleTestCase):
    def test_no_travel_route_never_wins(self):
        # Route 0 has no Severe miles but 40 No-Travel miles; route 1 is
        # merely Severe in places. Safety floor: route 1 must win.
        summaries = [summary(no_travel=40, severe=0), summary(severe=30)]
        reasons = recommendation_reasons(summaries, 1)
        self.assertTrue(any("No-Travel" in r for r in reasons))

    def test_reasons_only_claim_true_things(self):
        summaries = [
            summary(severe=10, high=50, avg=1.2, seconds=36000),
            summary(severe=0, high=80, avg=0.9, seconds=39600),
        ]
        reasons = recommendation_reasons(summaries, 1)
        joined = " ".join(reasons)
        self.assertIn("Fewest severe-weather miles", joined)
        self.assertIn("Lowest average weather risk", joined)
        # Winner has MORE high miles and is slower: must not claim otherwise.
        self.assertNotIn("Fewest high-risk miles", joined)
        self.assertNotIn("fastest", joined)
        self.assertIn("extra driving", joined)


class CorridorTests(SimpleTestCase):
    def test_point_count_capped(self):
        geometry = straight_route(1000, 15)["geometry"]["coordinates"]
        points = corridor_points(geometry)
        # <= 46 along-route positions x 3 (centre + two offsets)
        self.assertLessEqual(len(points), 46 * 3)
        self.assertGreater(len(points), 30)


class GeometryTests(SimpleTestCase):
    def test_simplify_keeps_endpoints_and_reduces_points(self):
        from routing_api.services.planner import simplify_geometry

        coords = [[-100 + i * 0.01, 40 + (0.001 if i % 2 else -0.001)] for i in range(500)]
        simplified = simplify_geometry(coords)
        self.assertEqual(simplified[0], coords[0])
        self.assertEqual(simplified[-1], coords[-1])
        self.assertLess(len(simplified), 20)

    def test_multi_leg_annotations_concatenated(self):
        # Waypoint routes have one leg per via point; sampling must use all.
        route = straight_route(100, 2)
        annotation = route["legs"][0]["annotation"]
        half = len(annotation["distance"]) // 2
        route["legs"] = [
            {"annotation": {"distance": annotation["distance"][:half],
                            "duration": annotation["duration"][:half]}},
            {"annotation": {"distance": annotation["distance"][half:],
                            "duration": annotation["duration"][half:]}},
        ]
        checkpoints, total, duration = sample_checkpoints(route, 25, DEPARTURE)
        self.assertAlmostEqual(total, 100, places=1)
        self.assertEqual(duration, 7200)
        self.assertEqual(checkpoints[-1]["miles_from_start"], 100)


class RouteNameTests(SimpleTestCase):
    def _route_with_refs(self, refs_miles, total_miles):
        return {
            "distance": total_miles * 1609.344,
            "legs": [
                {
                    "steps": [
                        {"ref": ref, "distance": miles * 1609.344}
                        for ref, miles in refs_miles
                    ]
                }
            ],
        }

    def test_names_top_two_interstates_by_distance(self):
        from routing_api.services.planner import route_name

        # Mirrors real OSRM refs for Chicago -> Denver.
        route = self._route_with_refs(
            [("I 88; IL 110", 135), ("I 80 Expr", 355), ("I 80", 232),
             ("I 80; US 6", 73), ("I 76", 180), ("", 30)],
            total_miles=1005,
        )
        self.assertEqual(route_name(route), "Via I-80 & I-76")

    def test_no_refs_no_name(self):
        from routing_api.services.planner import route_name

        self.assertIsNone(route_name(self._route_with_refs([("", 100)], 100)))
        self.assertIsNone(route_name({"distance": 1000, "legs": []}))

    def test_short_highway_not_named(self):
        from routing_api.services.planner import route_name

        route = self._route_with_refs([("I 80", 900), ("I 76", 20)], 1000)
        self.assertEqual(route_name(route), "Via I-80")


class HeatmapMetricTests(SimpleTestCase):
    def test_heatmap_ships_raw_metrics_per_hour(self):
        from unittest.mock import patch

        from routing_api.services.planner import build_heatmap
        from routing_api.tests.test_api import fake_series

        geometry = straight_route(200, 3)["geometry"]["coordinates"]
        with patch(
            "routing_api.services.planner.fetch_hourly_series",
            side_effect=fake_series,
        ):
            result = build_heatmap(geometry, DEPARTURE, 36000)
        self.assertEqual(len(result["hours"]), 49)
        point = result["points"][0]
        for key in ("risk_scores", "wind_mph", "rain_in_hr", "snow_in_hr"):
            self.assertEqual(len(point[key]), 49, key)
        self.assertEqual(point["wind_mph"][0], 10.0)
