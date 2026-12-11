"""Nominatim geocoding proxy (OpenStreetMap, no API key).

Proxied through the backend so we can send a proper User-Agent (required by
Nominatim's usage policy), cache results, and keep the frontend simple.
"""

import hashlib

import requests
from django.core.cache import cache

from .errors import UpstreamError, upstream_message

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "weather-truck-routing-assessment/1.0"
CACHE_TTL_SECONDS = 24 * 60 * 60


def search_places(query: str, limit: int = 6) -> list[dict]:
    """Return [{label, lat, lng}] for a free-text place query."""
    cache_key = "geocode:" + hashlib.sha256(
        query.strip().lower().encode()
    ).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        response = requests.get(
            NOMINATIM_URL,
            params={
                "q": query,
                "format": "jsonv2",
                "limit": limit,
                "addressdetails": 1,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=10,
        )
        response.raise_for_status()
        results = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise UpstreamError(upstream_message("Place search", exc)) from exc

    places = [
        {
            "label": item["display_name"],
            "lat": float(item["lat"]),
            "lng": float(item["lon"]),
        }
        for item in results
    ]
    cache.set(cache_key, places, CACHE_TTL_SECONDS)
    return places
