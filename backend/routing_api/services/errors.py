"""Shared error type for upstream (OSRM / Nominatim / weather) failures."""

import requests


class UpstreamError(Exception):
    """An external API failed or returned something unusable.

    Views translate this into a 502 with the message, so the frontend can
    show a clear, honest error instead of a stack trace.
    """


def upstream_message(service: str, exc: Exception) -> str:
    """User-safe message for an upstream failure (never leaks request URLs)."""
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"{service} unavailable (HTTP {exc.response.status_code}). Try again shortly."
    if isinstance(exc, requests.Timeout):
        return f"{service} timed out. Try again shortly."
    return f"{service} unavailable. Try again shortly."
