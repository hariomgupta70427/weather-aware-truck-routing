"""Weather-risk classification, implemented exactly from the assessment spec.

Threshold tables (spec):

    Condition | Low    | Moderate  | High      | Severe    | No Travel
    Wind      | <25mph | 25-34 mph | 35-44 mph | 45-54 mph | >=55 mph
    Rain      | <0.10  | 0.10-0.25 | 0.25-0.50 | 0.50-1.00 | >1.00 in/hr
    Snow      | <0.5   | 0.5-1.0   | 1.0-2.0   | 2.0-3.0   | >3.0 in/hr

The spec writes wind bands as whole numbers, so fractional wind speeds use
half-open bands: [25, 35) is Moderate, [35, 45) is High, [45, 55) is Severe.
Rain/snow "No Travel" is strictly greater than the top of the Severe band,
so those upper bounds are inclusive: exactly 1.00 in/hr of rain is Severe,
1.01 in/hr is No Travel.

Load rules (spec), applied on top of the condition classification:
    - wind >= 55 mph                -> No Travel for any load
    - wind 45-54 mph + load >30,000 -> No Travel
    - wind 35-44 mph + load >40,000 -> Severe

A checkpoint's risk is the worst of wind/rain/snow, then load rules apply.
"""

from enum import Enum


class RiskLevel(str, Enum):
    LOW = "Low"
    MODERATE = "Moderate"
    HIGH = "High"
    SEVERE = "Severe"
    NO_TRAVEL = "No Travel"

    @property
    def score(self) -> int:
        """Numeric severity 0-4, used for weighted average risk."""
        return _SCORES[self]


_SCORES = {
    RiskLevel.LOW: 0,
    RiskLevel.MODERATE: 1,
    RiskLevel.HIGH: 2,
    RiskLevel.SEVERE: 3,
    RiskLevel.NO_TRAVEL: 4,
}


def _require_non_negative(name: str, value: float) -> None:
    if value is None or value < 0:
        raise ValueError(f"{name} must be a non-negative number, got {value!r}")


def classify_wind(wind_mph: float) -> RiskLevel:
    _require_non_negative("wind_mph", wind_mph)
    if wind_mph < 25:
        return RiskLevel.LOW
    if wind_mph < 35:
        return RiskLevel.MODERATE
    if wind_mph < 45:
        return RiskLevel.HIGH
    if wind_mph < 55:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def classify_rain(rain_in_hr: float) -> RiskLevel:
    _require_non_negative("rain_in_hr", rain_in_hr)
    if rain_in_hr < 0.10:
        return RiskLevel.LOW
    if rain_in_hr <= 0.25:
        return RiskLevel.MODERATE
    if rain_in_hr <= 0.50:
        return RiskLevel.HIGH
    if rain_in_hr <= 1.00:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def classify_snow(snow_in_hr: float) -> RiskLevel:
    _require_non_negative("snow_in_hr", snow_in_hr)
    if snow_in_hr < 0.5:
        return RiskLevel.LOW
    if snow_in_hr <= 1.0:
        return RiskLevel.MODERATE
    if snow_in_hr <= 2.0:
        return RiskLevel.HIGH
    if snow_in_hr <= 3.0:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def apply_load_rules(
    level: RiskLevel, wind_mph: float, load_weight_lb: float
) -> RiskLevel:
    """Upgrade `level` when the spec's load rules bite. Never downgrades."""
    _require_non_negative("load_weight_lb", load_weight_lb)
    if wind_mph >= 55:
        return RiskLevel.NO_TRAVEL
    if 45 <= wind_mph < 55 and load_weight_lb > 30_000:
        return RiskLevel.NO_TRAVEL
    if 35 <= wind_mph < 45 and load_weight_lb > 40_000:
        # Only an upgrade: if rain/snow already made it No Travel, keep that.
        if level.score < RiskLevel.SEVERE.score:
            return RiskLevel.SEVERE
    return level


def classify_conditions(
    wind_mph: float,
    rain_in_hr: float,
    snow_in_hr: float,
    load_weight_lb: float,
) -> RiskLevel:
    """Overall checkpoint risk: worst condition, then load rules."""
    worst = max(
        classify_wind(wind_mph),
        classify_rain(rain_in_hr),
        classify_snow(snow_in_hr),
        key=lambda level: level.score,
    )
    return apply_load_rules(worst, wind_mph, load_weight_lb)


def explain_conditions(
    wind_mph: float,
    rain_in_hr: float,
    snow_in_hr: float,
    load_weight_lb: float,
) -> tuple[RiskLevel, str]:
    """Risk level plus a short, truthful reason naming the driver.

    The reason names the worst condition; when a load rule escalates the
    level beyond the plain weather classification, it says so explicitly,
    because that is the part dispatchers most often miss.
    """
    factors = [
        (classify_wind(wind_mph), f"Wind {wind_mph:.0f} mph"),
        (classify_rain(rain_in_hr), f"Rain {rain_in_hr:.2f} in/hr"),
        (classify_snow(snow_in_hr), f"Snow {snow_in_hr:.2f} in/hr"),
    ]
    worst_level, worst_label = max(factors, key=lambda f: f[0].score)
    level = apply_load_rules(worst_level, wind_mph, load_weight_lb)

    if level.score > worst_level.score:
        # A load rule escalated it; wind is always the trigger.
        return level, (
            f"Wind {wind_mph:.0f} mph with a {load_weight_lb:,.0f} lb load "
            f"escalates to {level.value}"
        )
    if level is RiskLevel.LOW:
        return level, "Calm conditions for this load"
    return level, f"{worst_label} drives {level.value} risk"
