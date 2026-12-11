"""Hourly weather client: Open-Meteo primary, MET Norway fallback.

Both are free and keyless. Open-Meteo is primary because it reports rain
and snowfall separately. Its free tier has a per-IP daily limit, though,
and a hosted demo can share an IP with other tenants — so if Open-Meteo
fails (429 or otherwise), we fall back to MET Norway's locationforecast
API rather than failing the whole route comparison. The response tells
the frontend which source served the data (`weather_source`).

MET Norway caveat: it reports total precipitation, not rain vs snow. In
fallback mode we split by air temperature (<= 1 C: precipitation counts
as snow, converted at a standard 10:1 snow-to-water ratio; above that:
rain). That is an estimate, and the README/UI say so.

Other design points:
- Batching: Open-Meteo accepts comma-separated latitude/longitude lists,
  so all checkpoints across all routes are fetched in a few requests
  (chunked at 50 locations), never one request per checkpoint. Duplicate
  coordinates (routes share origin/destination) are fetched once.
- Units: we request wind in mph and precipitation in inches, but do NOT
  trust that blindly — the response carries an `hourly_units` block and
  we convert from whatever unit it reports (snowfall in particular has
  historically come back in cm even when rain is in inches). Everything
  leaving this module is mph and inches/hour, matching the spec tables.
- Caching: normalized series are cached for 15 minutes.
- Time: all timestamps are UTC. For a checkpoint we pick the forecast
  hour nearest its ETA.
"""

import bisect
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone

import requests
from django.core.cache import cache

from .errors import UpstreamError, upstream_message

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
MET_NORWAY_URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
USER_AGENT = "weather-truck-routing-assessment/1.0"
CACHE_TTL_SECONDS = 15 * 60
CHUNK_SIZE = 50

# Conversion factors into spec units (mph, inches/hour).
_WIND_TO_MPH = {"mp/h": 1.0, "mph": 1.0, "km/h": 0.621371, "m/s": 2.23694, "kn": 1.15078}
_PRECIP_TO_INCH = {"inch": 1.0, "in": 1.0, "mm": 1 / 25.4, "cm": 1 / 2.54}


def _convert(values, unit: str, table: dict) -> list[float]:
    factor = table.get((unit or "").strip().lower())
    if factor is None:
        raise UpstreamError(f"Unexpected weather unit from Open-Meteo: {unit!r}")
    # Open-Meteo can return nulls at the edges of the forecast window;
    # treat a missing reading as 0 rather than failing the whole route.
    return [round((v or 0) * factor, 4) for v in values]


# ---------------------------------------------------------------------------
# Open-Meteo (primary)
# ---------------------------------------------------------------------------

def _open_meteo_chunk(coords, start: date, end: date) -> list[dict]:
    try:
        response = requests.get(
            OPEN_METEO_URL,
            params={
                "latitude": ",".join(f"{lat:.4f}" for lat, _ in coords),
                "longitude": ",".join(f"{lng:.4f}" for _, lng in coords),
                "hourly": "wind_speed_10m,rain,snowfall",
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
                "timezone": "UTC",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
            },
            headers={"User-Agent": USER_AGENT},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise UpstreamError(upstream_message("Weather service (Open-Meteo)", exc)) from exc

    # One location -> dict; multiple locations -> list of dicts.
    locations = payload if isinstance(payload, list) else [payload]
    if len(locations) != len(coords):
        raise UpstreamError("Weather service returned an unexpected response.")

    series = []
    for location in locations:
        units = location.get("hourly_units", {})
        hourly = location.get("hourly", {})
        series.append(
            {
                "times": hourly.get("time", []),
                "wind_mph": _convert(
                    hourly.get("wind_speed_10m", []),
                    units.get("wind_speed_10m", "mp/h"),
                    _WIND_TO_MPH,
                ),
                "rain_in_hr": _convert(
                    hourly.get("rain", []), units.get("rain", "inch"), _PRECIP_TO_INCH
                ),
                "snow_in_hr": _convert(
                    hourly.get("snowfall", []),
                    units.get("snowfall", "inch"),
                    _PRECIP_TO_INCH,
                ),
                "source": "open-meteo",
            }
        )
    return series


def _fetch_open_meteo(coords, start: date, end: date) -> list[dict]:
    series: list[dict] = []
    for i in range(0, len(coords), CHUNK_SIZE):
        series.extend(_open_meteo_chunk(coords[i : i + CHUNK_SIZE], start, end))
    return series


# ---------------------------------------------------------------------------
# MET Norway (fallback)
# ---------------------------------------------------------------------------

def _met_series_from_payload(payload: dict, start: date, end: date) -> dict:
    """Normalize a MET Norway compact payload onto an hourly UTC grid."""
    entries = payload["properties"]["timeseries"]
    parsed = []
    for entry in entries:
        when = datetime.fromisoformat(entry["time"].replace("Z", "+00:00"))
        details = entry["data"]["instant"]["details"]
        next_1h = entry["data"].get("next_1_hours", {}).get("details", {})
        next_6h = entry["data"].get("next_6_hours", {}).get("details", {})
        if "precipitation_amount" in next_1h:
            precip_mm = next_1h["precipitation_amount"]
        elif "precipitation_amount" in next_6h:
            precip_mm = next_6h["precipitation_amount"] / 6
        else:
            precip_mm = 0.0
        parsed.append(
            (
                when,
                details.get("wind_speed", 0) * _WIND_TO_MPH["m/s"],
                precip_mm,
                details.get("air_temperature", 10),
            )
        )
    parsed.sort(key=lambda item: item[0])
    entry_times = [item[0] for item in parsed]

    times, wind, rain, snow = [], [], [], []
    hour = datetime.combine(start, time.min, tzinfo=timezone.utc)
    last = datetime.combine(end, time(23), tzinfo=timezone.utc)
    while hour <= last:
        # Latest forecast entry at or before this hour (entries are hourly
        # for ~2.5 days, then 6-hourly; carrying the last value forward is
        # the standard way to read this API).
        idx = bisect.bisect_right(entry_times, hour) - 1
        _, wind_mph, precip_mm, temp_c = parsed[max(idx, 0)]
        if temp_c <= 1.0:
            # Snow: 10:1 snow-to-water ratio, mm water -> inches of snow.
            rain.append(0.0)
            snow.append(round(precip_mm * 10 / 25.4, 4))
        else:
            rain.append(round(precip_mm / 25.4, 4))
            snow.append(0.0)
        times.append(hour.strftime("%Y-%m-%dT%H:%M"))
        wind.append(round(wind_mph, 4))
        hour += timedelta(hours=1)

    return {
        "times": times,
        "wind_mph": wind,
        "rain_in_hr": rain,
        "snow_in_hr": snow,
        "source": "met-norway",
    }


def _fetch_met_norway_one(args) -> dict:
    (lat, lng), start, end = args
    try:
        response = requests.get(
            MET_NORWAY_URL,
            params={"lat": f"{lat:.4f}", "lon": f"{lng:.4f}"},
            headers={"User-Agent": USER_AGENT},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise UpstreamError(upstream_message("Weather service (MET Norway)", exc)) from exc
    return _met_series_from_payload(payload, start, end)


def _fetch_met_norway(coords, start: date, end: date) -> list[dict]:
    # One request per coordinate, so run them concurrently (bounded).
    with ThreadPoolExecutor(max_workers=12) as pool:
        return list(pool.map(_fetch_met_norway_one, [(c, start, end) for c in coords]))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_hourly_series(
    coords: list[tuple[float, float]], start: date, end: date
) -> list[dict]:
    """Hourly weather series for each coordinate, aligned with `coords`.

    Each series: {"times": [iso...], "wind_mph": [...], "rain_in_hr": [...],
                  "snow_in_hr": [...], "source": "open-meteo"|"met-norway"}
    """
    if not coords:
        return []
    rounded = [(round(lat, 4), round(lng, 4)) for lat, lng in coords]
    cache_key = "weather:" + hashlib.sha256(
        json.dumps([rounded, start.isoformat(), end.isoformat()]).encode()
    ).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    unique = list(dict.fromkeys(rounded))  # dedupe, keep order
    try:
        unique_series = _fetch_open_meteo(unique, start, end)
    except UpstreamError:
        unique_series = _fetch_met_norway(unique, start, end)
    by_coord = dict(zip(unique, unique_series))
    series = [by_coord[coord] for coord in rounded]

    cache.set(cache_key, series, CACHE_TTL_SECONDS)
    return series


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def weather_at(series: dict, when: datetime) -> dict:
    """Weather from `series` at the forecast hour nearest `when` (UTC).

    Returns wind/rain/snow plus the forecast hour actually used and whether
    `when` fell outside the available window (clamped to the nearest edge).
    """
    times = [_parse_time(t) for t in series["times"]]
    if not times:
        raise UpstreamError("Weather service returned no forecast hours.")
    when_utc = when.astimezone(timezone.utc)
    idx = bisect.bisect_left(times, when_utc)
    candidates = [i for i in (idx - 1, idx) if 0 <= i < len(times)]
    best = min(candidates, key=lambda i: abs((times[i] - when_utc).total_seconds()))
    return {
        "wind_mph": series["wind_mph"][best],
        "rain_in_hr": series["rain_in_hr"][best],
        "snow_in_hr": series["snow_in_hr"][best],
        "forecast_time": times[best],
        "clamped": when_utc < times[0] or when_utc > times[-1],
    }
