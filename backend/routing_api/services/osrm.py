"""OSRM routing client (public demo server, no API key).

We ask for up to 3 alternative routes with full GeoJSON geometry and
per-segment distance/duration annotations. The annotations are what let us
compute an accurate cumulative ETA at any point along the route (see
planner.sample_checkpoints), instead of assuming a constant speed.

Reality check: OSRM's alternatives algorithm often returns only 1-2 routes
(Chicago->Denver returns 2; Seattle->Portland returns 1), while the spec
asks for 3 options. So when alternatives come up short, we generate the
remaining options the way a dispatcher would: route via an intermediate
corridor waypoint offset perpendicular from the main route's midpoint
(OSRM snaps it to the nearest road). Candidates are accepted only if they
are genuinely distinct from existing routes and not absurdly longer.
Each route is tagged `route_source` so the UI/README can be transparent
about which options came from alternatives vs waypoints.
"""

import hashlib
import json
import math

import requests
from django.core.cache import cache

from .errors import UpstreamError, upstream_message

OSRM_BASE = "https://router.project-osrm.org/route/v1/driving"
USER_AGENT = "weather-truck-routing-assessment/1.0"
CACHE_TTL_SECONDS = 60 * 60  # routes for the same corridor rarely change
MAX_ROUTES = 3
# Perpendicular waypoint offsets, as a fraction of the straight-line
# origin->destination distance, tried in order until we have 3 routes.
WAYPOINT_OFFSETS = (0.12, -0.12, 0.2, -0.2, 0.07, -0.07)
MAX_DETOUR_RATIO = 1.6  # reject waypoint routes >60% longer than the main route


def _request_routes(coord_pairs: list[tuple[float, float]], alternatives) -> list[dict]:
    coords = ";".join(f"{lng},{lat}" for lng, lat in coord_pairs)
    try:
        response = requests.get(
            f"{OSRM_BASE}/{coords}",
            params={
                "alternatives": alternatives,
                "overview": "full",
                "geometries": "geojson",
                "annotations": "duration,distance",
                # Steps carry road refs (e.g. "I 80; US 6") used to name
                # routes by their main highways; see planner.route_name.
                "steps": "true",
            },
            headers={"User-Agent": USER_AGENT},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise UpstreamError(upstream_message("Routing service", exc)) from exc
    if payload.get("code") != "Ok":
        return []
    return payload.get("routes") or []


def _midpoint(route: dict) -> tuple[float, float]:
    coords = route["geometry"]["coordinates"]
    lng, lat = coords[len(coords) // 2]
    return lat, lng


def _is_distinct(candidate: dict, existing: list[dict]) -> bool:
    """True if the candidate is not basically an existing route again."""
    cand_mid = _midpoint(candidate)
    for route in existing:
        dist_ratio = candidate["distance"] / route["distance"]
        mid = _midpoint(route)
        # ~69 miles per degree; rough midpoint separation is enough here.
        mid_sep_miles = 69 * math.hypot(cand_mid[0] - mid[0], cand_mid[1] - mid[1])
        if abs(dist_ratio - 1) < 0.03 and mid_sep_miles < 15:
            return False
    return True


def _waypoint(origin: dict, destination: dict, main_route: dict, offset_fraction: float):
    """Point offset perpendicular from the main route's midpoint."""
    mid_lat, mid_lng = _midpoint(main_route)
    dlat = destination["lat"] - origin["lat"]
    dlng = destination["lng"] - origin["lng"]
    straight_degrees = math.hypot(dlat, dlng) or 1.0
    # Unit perpendicular in (lat, lng) space.
    perp_lat, perp_lng = -dlng / straight_degrees, dlat / straight_degrees
    offset_degrees = offset_fraction * straight_degrees
    return (
        mid_lng + perp_lng * offset_degrees,
        mid_lat + perp_lat * offset_degrees,
    )  # (lng, lat) for OSRM


def get_routes(origin: dict, destination: dict) -> list[dict]:
    """Return up to 3 route dicts for origin -> destination.

    origin/destination: {"lat": float, "lng": float}
    Each route carries `route_source`: "alternative" or "waypoint".
    """
    cache_key = "osrm:v2:" + hashlib.sha256(
        json.dumps([origin, destination], sort_keys=True).encode()
    ).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    routes = _request_routes(
        [(origin["lng"], origin["lat"]), (destination["lng"], destination["lat"])],
        alternatives=MAX_ROUTES,
    )
    if not routes:
        raise UpstreamError(
            "No drivable route found between those places. "
            "Try places connected by road."
        )
    routes = routes[:MAX_ROUTES]
    for route in routes:
        route["route_source"] = "alternative"

    if len(routes) < MAX_ROUTES:
        main = routes[0]
        for offset in WAYPOINT_OFFSETS:
            if len(routes) >= MAX_ROUTES:
                break
            waypoint = _waypoint(origin, destination, main, offset)
            candidates = _request_routes(
                [
                    (origin["lng"], origin["lat"]),
                    waypoint,
                    (destination["lng"], destination["lat"]),
                ],
                alternatives="false",
            )
            if not candidates:
                continue
            candidate = candidates[0]
            if candidate["distance"] > main["distance"] * MAX_DETOUR_RATIO:
                continue
            if not _is_distinct(candidate, routes):
                continue
            candidate["route_source"] = "waypoint"
            routes.append(candidate)

    cache.set(cache_key, routes, CACHE_TTL_SECONDS)
    return routes
