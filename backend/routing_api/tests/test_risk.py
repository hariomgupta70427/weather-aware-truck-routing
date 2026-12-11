"""Boundary tests for every risk threshold and load rule in the spec."""

from django.test import SimpleTestCase

from routing_api.services.risk import (
    RiskLevel,
    classify_conditions,
    classify_rain,
    classify_snow,
    classify_wind,
)

LIGHT_LOAD = 10_000  # below both load-rule weights


class WindThresholdTests(SimpleTestCase):
    def test_boundaries(self):
        cases = [
            (0, RiskLevel.LOW),
            (24.9, RiskLevel.LOW),
            (25, RiskLevel.MODERATE),
            (34, RiskLevel.MODERATE),
            (34.9, RiskLevel.MODERATE),
            (35, RiskLevel.HIGH),
            (44, RiskLevel.HIGH),
            (44.9, RiskLevel.HIGH),
            (45, RiskLevel.SEVERE),
            (54, RiskLevel.SEVERE),
            (54.9, RiskLevel.SEVERE),
            (55, RiskLevel.NO_TRAVEL),
            (80, RiskLevel.NO_TRAVEL),
        ]
        for wind, expected in cases:
            with self.subTest(wind=wind):
                self.assertEqual(classify_wind(wind), expected)

    def test_negative_rejected(self):
        with self.assertRaises(ValueError):
            classify_wind(-1)


class RainThresholdTests(SimpleTestCase):
    def test_boundaries(self):
        cases = [
            (0, RiskLevel.LOW),
            (0.09, RiskLevel.LOW),
            (0.10, RiskLevel.MODERATE),
            (0.25, RiskLevel.MODERATE),
            (0.26, RiskLevel.HIGH),
            (0.50, RiskLevel.HIGH),
            (0.51, RiskLevel.SEVERE),
            (1.00, RiskLevel.SEVERE),
            (1.01, RiskLevel.NO_TRAVEL),
        ]
        for rain, expected in cases:
            with self.subTest(rain=rain):
                self.assertEqual(classify_rain(rain), expected)


class SnowThresholdTests(SimpleTestCase):
    def test_boundaries(self):
        cases = [
            (0, RiskLevel.LOW),
            (0.49, RiskLevel.LOW),
            (0.5, RiskLevel.MODERATE),
            (1.0, RiskLevel.MODERATE),
            (1.01, RiskLevel.HIGH),
            (2.0, RiskLevel.HIGH),
            (2.01, RiskLevel.SEVERE),
            (3.0, RiskLevel.SEVERE),
            (3.01, RiskLevel.NO_TRAVEL),
        ]
        for snow, expected in cases:
            with self.subTest(snow=snow):
                self.assertEqual(classify_snow(snow), expected)


class LoadRuleTests(SimpleTestCase):
    def test_55mph_no_travel_any_load(self):
        self.assertEqual(
            classify_conditions(55, 0, 0, 0), RiskLevel.NO_TRAVEL
        )
        self.assertEqual(
            classify_conditions(60, 0, 0, LIGHT_LOAD), RiskLevel.NO_TRAVEL
        )

    def test_45_to_54_heavy_load_no_travel(self):
        # >30,000 lb in 45-54 mph wind -> No Travel (base would be Severe).
        self.assertEqual(
            classify_conditions(45, 0, 0, 30_001), RiskLevel.NO_TRAVEL
        )
        self.assertEqual(
            classify_conditions(54.9, 0, 0, 45_000), RiskLevel.NO_TRAVEL
        )
        # Exactly 30,000 lb is not ">30,000", so it stays Severe.
        self.assertEqual(
            classify_conditions(50, 0, 0, 30_000), RiskLevel.SEVERE
        )
        # Light load in the same wind stays Severe.
        self.assertEqual(
            classify_conditions(50, 0, 0, LIGHT_LOAD), RiskLevel.SEVERE
        )

    def test_35_to_44_very_heavy_load_severe(self):
        # >40,000 lb in 35-44 mph wind -> Severe (base would be High).
        self.assertEqual(
            classify_conditions(35, 0, 0, 40_001), RiskLevel.SEVERE
        )
        self.assertEqual(
            classify_conditions(44.9, 0, 0, 80_000), RiskLevel.SEVERE
        )
        # Exactly 40,000 lb is not ">40,000", so it stays High.
        self.assertEqual(
            classify_conditions(40, 0, 0, 40_000), RiskLevel.HIGH
        )
        # 35,000 lb triggers neither rule at 40 mph.
        self.assertEqual(
            classify_conditions(40, 0, 0, 35_000), RiskLevel.HIGH
        )

    def test_load_rule_never_downgrades(self):
        # Rain already No Travel; the 35-44 mph load rule must not pull it
        # down to Severe.
        self.assertEqual(
            classify_conditions(40, 1.5, 0, 50_000), RiskLevel.NO_TRAVEL
        )


class WorstConditionTests(SimpleTestCase):
    def test_worst_of_three_wins(self):
        # Calm wind, moderate rain, severe snow -> Severe.
        self.assertEqual(
            classify_conditions(10, 0.2, 2.5, LIGHT_LOAD), RiskLevel.SEVERE
        )
        # High wind, low rain, low snow -> High.
        self.assertEqual(
            classify_conditions(40, 0.05, 0.1, LIGHT_LOAD), RiskLevel.HIGH
        )
        # Everything calm -> Low.
        self.assertEqual(
            classify_conditions(5, 0, 0, LIGHT_LOAD), RiskLevel.LOW
        )


class ExplainTests(SimpleTestCase):
    def test_load_escalation_named(self):
        from routing_api.services.risk import explain_conditions

        level, reason = explain_conditions(47, 0, 0, 36_000)
        self.assertEqual(level, RiskLevel.NO_TRAVEL)
        self.assertIn("36,000 lb", reason)
        self.assertIn("escalates", reason)

    def test_worst_condition_named(self):
        from routing_api.services.risk import explain_conditions

        level, reason = explain_conditions(10, 0.2, 2.5, LIGHT_LOAD)
        self.assertEqual(level, RiskLevel.SEVERE)
        self.assertIn("Snow", reason)

    def test_calm_reason(self):
        from routing_api.services.risk import explain_conditions

        level, reason = explain_conditions(5, 0, 0, LIGHT_LOAD)
        self.assertEqual(level, RiskLevel.LOW)
        self.assertIn("Calm", reason)
