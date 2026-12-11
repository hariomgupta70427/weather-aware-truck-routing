"""Route planning: checkpoint sampling, risk summaries, recommendation.

Flow for one search:
1. OSRM returns up to 3 routes, each with geometry plus per-segment
   distance/duration annotations.
2. From the annotations we build cumulative distance/duration at every
   geometry vertex. A checkpoint every N miles is then located by linear
   interpolation inside its segment, which gives both its position and an
   ETA that respects real road speeds (slow city segments vs fast highway)
   instead of assuming one average speed for the whole trip.
3. Weather for every checkpoint on every route is fetched in batched
   Open-Meteo requests, at each checkpoint's ETA.
4. Each checkpoint is classified with the spec's risk/load rules. The miles
   attributed to a checkpoint's risk are the distance to the next checkpoint
   (the final checkpoint is the destination, with 0 attributed miles), so
   risk miles always sum to the route distance.
5. Routes are ranked lexicographically: fewest No-Travel miles first (a
   safety floor — the spec lists Severe first, but a route you must not
   drive cannot win), then the spec's order: fewest Severe miles, fewest
   High miles, lowest distance-weighted average risk, shortest travel time.
"""

import math
import re
from datetime import datetime, timedelta, timezone

from .risk import RiskLevel, classify_conditions, explain_conditions
from .weather import fetch_hourly_series, weather_at

METERS_PER_MILE = 1609.344
EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1, lng1, lat2, lng2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def _cumulative(route: dict) -> tuple[list, list[float], list[float]]:
    """Geometry coordinates with cumulative miles/seconds at each vertex."""
    coords = route["geometry"]["coordinates"]  # [lng, lat] pairs
    # One leg per via point; concatenate annotations across legs.
    seg_dist_m, seg_dur_s = [], []
    for leg in route.get("legs") or []:
        annotation = leg.get("annotation") or {}
        seg_dist_m.extend(annotation.get("distance") or [])
        seg_dur_s.extend(annotation.get("duration") or [])

    if len(seg_dist_m) != len(coords) - 1:
        # Fallback if annotations are missing: haversine segment lengths and
        # duration allocated in proportion to distance.
        seg_dist_m = [
            haversine_miles(c1[1], c1[0], c2[1], c2[0]) * METERS_PER_MILE
            for c1, c2 in zip(coords, coords[1:])
        ]
        total = sum(seg_dist_m) or 1
        seg_dur_s = [route["duration"] * d / total for d in seg_dist_m]

    cum_miles, cum_seconds = [0.0], [0.0]
    for dist_m, dur_s in zip(seg_dist_m, seg_dur_s):
        cum_miles.append(cum_miles[-1] + dist_m / METERS_PER_MILE)
        cum_seconds.append(cum_seconds[-1] + dur_s)
    return coords, cum_miles, cum_seconds


def _point_at(coords, cum_miles, cum_seconds, target_miles):
    """Interpolated (lat, lng, seconds_from_start) at `target_miles`."""
    if target_miles <= 0:
        return coords[0][1], coords[0][0], 0.0
    if target_miles >= cum_miles[-1]:
        return coords[-1][1], coords[-1][0], cum_seconds[-1]
    # Binary search for the segment containing the target.
    lo, hi = 0, len(cum_miles) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if cum_miles[mid] <= target_miles:
            lo = mid
        else:
            hi = mid
    seg_miles = cum_miles[hi] - cum_miles[lo]
    frac = 0.0 if seg_miles == 0 else (target_miles - cum_miles[lo]) / seg_miles
    lng = coords[lo][0] + frac * (coords[hi][0] - coords[lo][0])
    lat = coords[lo][1] + frac * (coords[hi][1] - coords[lo][1])
    seconds = cum_seconds[lo] + frac * (cum_seconds[hi] - cum_seconds[lo])
    return lat, lng, seconds


def simplify_geometry(coords: list, tolerance_degrees: float = 0.004) -> list:
    """Douglas-Peucker simplification for the display geometry.

    A 1,000-mile OSRM route has ~10k vertices; shipping all of them makes
    the payload heavy and the map sluggish. ~0.004 degrees (~450 m) keeps
    the line visually identical at corridor zoom levels. Checkpoint maths
    always uses the full geometry; only the drawn line is simplified.
    """
    if len(coords) <= 2:
        return coords
    keep = [False] * len(coords)
    keep[0] = keep[-1] = True
    stack = [(0, len(coords) - 1)]
    while stack:
        start, end = stack.pop()
        x1, y1 = coords[start]
        x2, y2 = coords[end]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        worst_idx, worst_dist = None, tolerance_degrees
        for i in range(start + 1, end):
            x, y = coords[i]
            if length == 0:
                dist = math.hypot(x - x1, y - y1)
            else:
                dist = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / length
            if dist > worst_dist:
                worst_idx, worst_dist = i, dist
        if worst_idx is not None:
            keep[worst_idx] = True
            stack.append((start, worst_idx))
            stack.append((worst_idx, end))
    return [coord for coord, kept in zip(coords, keep) if kept]


def sample_checkpoints(route: dict, interval_miles: int, departure: datetime):
    """Checkpoint positions/ETAs every `interval_miles`, plus destination."""
    coords, cum_miles, cum_seconds = _cumulative(route)
    total_miles = cum_miles[-1]

    targets = []
    mile = 0.0
    while mile < total_miles:
        targets.append(mile)
        mile += interval_miles
    targets.append(total_miles)

    checkpoints = []
    for i, target in enumerate(targets):
        lat, lng, seconds = _point_at(coords, cum_miles, cum_seconds, target)
        next_target = targets[i + 1] if i + 1 < len(targets) else target
        checkpoints.append(
            {
                "lat": round(lat, 6),
                "lng": round(lng, 6),
                "miles_from_start": round(target, 2),
                "segment_miles": round(next_target - target, 2),
                "eta": departure + timedelta(seconds=seconds),
            }
        )
    return checkpoints, total_miles, cum_seconds[-1]


def summarize(checkpoints: list[dict], duration_seconds: float) -> dict:
    """Risk miles per level + distance-weighted average risk for a route."""
    miles = {level: 0.0 for level in RiskLevel}
    weighted_score = 0.0
    total_segment_miles = 0.0
    for cp in checkpoints:
        level = RiskLevel(cp["risk"])
        miles[level] += cp["segment_miles"]
        weighted_score += level.score * cp["segment_miles"]
        total_segment_miles += cp["segment_miles"]
    return {
        "no_travel_miles": round(miles[RiskLevel.NO_TRAVEL], 1),
        "severe_miles": round(miles[RiskLevel.SEVERE], 1),
        "high_miles": round(miles[RiskLevel.HIGH], 1),
        "moderate_miles": round(miles[RiskLevel.MODERATE], 1),
        "low_miles": round(miles[RiskLevel.LOW], 1),
        "avg_risk_score": round(
            weighted_score / total_segment_miles, 3
        )
        if total_segment_miles
        else 0.0,
        "travel_time_seconds": int(duration_seconds),
    }


def _rank_key(summary: dict):
    return (
        summary["no_travel_miles"],
        summary["severe_miles"],
        summary["high_miles"],
        summary["avg_risk_score"],
        summary["travel_time_seconds"],
    )


def _fmt_duration(seconds: float) -> str:
    hours, minutes = divmod(int(seconds) // 60, 60)
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"


def recommendation_reasons(summaries: list[dict], winner: int) -> list[str]:
    """Plain-English reasons the winning route won. Only true claims."""
    win = summaries[winner]
    reasons = []
    if len(summaries) == 1:
        return ["Only one distinct route was found for this corridor."]

    def is_min(key):
        return win[key] == min(s[key] for s in summaries)

    if win["no_travel_miles"] == 0 and any(
        s["no_travel_miles"] > 0 for s in summaries
    ):
        reasons.append("Avoids all No-Travel weather for this load.")
    elif is_min("no_travel_miles") and win["no_travel_miles"] > 0:
        reasons.append(
            f"Fewest No-Travel miles ({win['no_travel_miles']:.0f} mi) — "
            "consider delaying departure."
        )
    if is_min("severe_miles"):
        reasons.append(f"Fewest severe-weather miles ({win['severe_miles']:.0f} mi).")
    if is_min("high_miles"):
        reasons.append(f"Fewest high-risk miles ({win['high_miles']:.0f} mi).")
    if is_min("avg_risk_score"):
        reasons.append(
            f"Lowest average weather risk ({win['avg_risk_score']:.2f} on a 0-4 scale)."
        )
    fastest = min(s["travel_time_seconds"] for s in summaries)
    if win["travel_time_seconds"] == fastest:
        reasons.append(f"Also the fastest route ({_fmt_duration(fastest)}).")
    else:
        reasons.append(
            f"Trades {_fmt_duration(win['travel_time_seconds'] - fastest)} of "
            "extra driving for safer weather."
        )
    return reasons


_INTERSTATE_RE = re.compile(r"^I[ -]?(\d{1,3})\b")
_US_HIGHWAY_RE = re.compile(r"^US[ -]?(\d{1,3})\b")


def route_name(route: dict) -> str | None:
    """Name a route by its main highways, from OSRM step road refs.

    OSRM step refs look like "I 80; US 6" or "I 80 Expr". We aggregate
    driven distance per normalised Interstate (falling back to US
    highways when a route uses none) and name the top two that each cover
    a meaningful share. Returns None when the data does not support a
    name, so the UI falls back to "Route N" rather than inventing one.
    """
    totals: dict[str, float] = {}
    for leg in route.get("legs") or []:
        for step in leg.get("steps") or []:
            distance = step.get("distance") or 0
            if not distance:
                continue
            for ref in (step.get("ref") or "").split(";"):
                ref = ref.strip()
                match = _INTERSTATE_RE.match(ref) or _US_HIGHWAY_RE.match(ref)
                if match:
                    prefix = "I" if ref.startswith("I") else "US"
                    key = f"{prefix}-{match.group(1)}"
                    totals[key] = totals.get(key, 0.0) + distance
                    break  # one highway identity per step; first ref wins
    if not totals:
        return None
    total_distance = route.get("distance") or sum(totals.values())
    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    # Prefer Interstates in the name when the route meaningfully uses any.
    interstates = [item for item in ranked if item[0].startswith("I-")]
    pool = interstates if interstates else ranked
    chosen = [
        name
        for name, dist in pool[:2]
        if dist >= 0.08 * total_distance and dist >= 25 * METERS_PER_MILE
    ]
    if not chosen:
        return None
    return "Via " + " & ".join(chosen)


def plan_routes(
    osrm_routes: list[dict],
    departure: datetime,
    load_weight_lb: float,
    interval_miles: int,
) -> dict:
    """Full pipeline: sample -> batched weather -> classify -> recommend."""
    sampled = [
        sample_checkpoints(route, interval_miles, departure)
        for route in osrm_routes
    ]

    # One batched weather fetch for every checkpoint on every route.
    all_points = [cp for checkpoints, _, _ in sampled for cp in checkpoints]
    start_date = min(cp["eta"] for cp in all_points).astimezone(timezone.utc).date()
    end_date = max(cp["eta"] for cp in all_points).astimezone(timezone.utc).date()
    series = fetch_hourly_series(
        [(cp["lat"], cp["lng"]) for cp in all_points], start_date, end_date
    )

    routes_out = []
    cursor = 0
    for route, (checkpoints, total_miles, duration_s) in zip(osrm_routes, sampled):
        for cp in checkpoints:
            wx = weather_at(series[cursor], cp["eta"])
            cursor += 1
            cp["wind_mph"] = round(wx["wind_mph"], 1)
            cp["rain_in_hr"] = round(wx["rain_in_hr"], 3)
            cp["snow_in_hr"] = round(wx["snow_in_hr"], 3)
            level, reason = explain_conditions(
                wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load_weight_lb
            )
            cp["risk"] = level.value
            cp["risk_reason"] = reason
            cp["eta_iso"] = cp.pop("eta").astimezone(timezone.utc).isoformat()
        routes_out.append(
            {
                "name": route_name(route),
                "geometry": simplify_geometry(route["geometry"]["coordinates"]),
                "route_source": route.get("route_source", "alternative"),
                "distance_miles": round(total_miles, 1),
                "duration_seconds": int(duration_s),
                "checkpoints": checkpoints,
                "summary": summarize(checkpoints, duration_s),
            }
        )

    summaries = [r["summary"] for r in routes_out]
    winner = min(range(len(summaries)), key=lambda i: _rank_key(summaries[i]))
    return {
        "weather_source": series[0].get("source", "open-meteo") if series else "open-meteo",
        "routes": routes_out,
        "recommended_route_index": winner,
        "recommendation_reasons": recommendation_reasons(summaries, winner),
    }


# --------------------------------------------------------------------------
# Heatmap corridor
# --------------------------------------------------------------------------

MAX_ALONG_POINTS = 36
CORRIDOR_OFFSET_MILES = 35


def corridor_points(geometry: list) -> list[tuple[float, float]]:
    """Sample points along a route plus perpendicular offsets either side.

    Returns at most MAX_ALONG_POINTS * 3 (lat, lng) points forming a band
    around the route, so the heatmap shows weather *around* the corridor,
    not just on the centre line.
    """
    coords = [(c[1], c[0]) for c in geometry]  # to (lat, lng)
    cum = [0.0]
    for (lat1, lng1), (lat2, lng2) in zip(coords, coords[1:]):
        cum.append(cum[-1] + haversine_miles(lat1, lng1, lat2, lng2))
    total = cum[-1]
    if total == 0:
        return [coords[0]]

    spacing = max(20.0, total / MAX_ALONG_POINTS)
    targets = []
    mile = 0.0
    while mile < total:
        targets.append(mile)
        mile += spacing
    targets.append(total)

    points = []
    seg = 0
    for target in targets:
        while seg < len(cum) - 2 and cum[seg + 1] < target:
            seg += 1
        seg_miles = cum[seg + 1] - cum[seg]
        frac = 0.0 if seg_miles == 0 else (target - cum[seg]) / seg_miles
        lat = coords[seg][0] + frac * (coords[seg + 1][0] - coords[seg][0])
        lng = coords[seg][1] + frac * (coords[seg + 1][1] - coords[seg][1])
        # Perpendicular direction of travel, for the side offsets.
        dlat = coords[seg + 1][0] - coords[seg][0]
        dlng = coords[seg + 1][1] - coords[seg][1]
        norm = math.hypot(dlat, dlng) or 1.0
        perp_lat, perp_lng = -dlng / norm, dlat / norm
        offset_deg = CORRIDOR_OFFSET_MILES / 69.0  # ~69 miles per degree lat
        for side in (-1, 0, 1):
            points.append(
                (
                    round(lat + side * perp_lat * offset_deg, 4),
                    round(lng + side * perp_lng * offset_deg, 4),
                )
            )
    return points


# Heat intensity per risk level (0-1 for leaflet.heat). Low is faintly
# visible so the corridor shape reads even in calm weather.
_INTENSITY = {
    RiskLevel.LOW: 0.15,
    RiskLevel.MODERATE: 0.4,
    RiskLevel.HIGH: 0.65,
    RiskLevel.SEVERE: 0.85,
    RiskLevel.NO_TRAVEL: 1.0,
}


def build_heatmap(geometry: list, departure: datetime, load_weight_lb: float) -> dict:
    """49 hourly risk values (departure hour +0..48) per corridor point.

    The whole 0-48h window ships in one payload, so the frontend slider is
    instant client-side with no refetch per tick.
    """
    anchor = departure.astimezone(timezone.utc).replace(
        minute=0, second=0, microsecond=0
    )
    hours = [anchor + timedelta(hours=h) for h in range(49)]
    points = corridor_points(geometry)
    series = fetch_hourly_series(points, hours[0].date(), hours[-1].date())

    out_points = []
    for (lat, lng), point_series in zip(points, series):
        intensities, scores = [], []
        wind, rain, snow = [], [], []
        for hour in hours:
            wx = weather_at(point_series, hour)
            level = classify_conditions(
                wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load_weight_lb
            )
            intensities.append(_INTENSITY[level])
            scores.append(level.score)
            # Raw metrics ship alongside risk so the frontend heatmap can
            # re-colour by wind/rain/snow without another request.
            wind.append(round(wx["wind_mph"], 1))
            rain.append(round(wx["rain_in_hr"], 3))
            snow.append(round(wx["snow_in_hr"], 3))
        out_points.append(
            {
                "lat": lat,
                "lng": lng,
                "intensities": intensities,
                "risk_scores": scores,
                "wind_mph": wind,
                "rain_in_hr": rain,
                "snow_in_hr": snow,
            }
        )

    return {
        "weather_source": series[0].get("source", "open-meteo") if series else "open-meteo",
        "hours": [h.isoformat() for h in hours],
        "points": out_points,
    }
