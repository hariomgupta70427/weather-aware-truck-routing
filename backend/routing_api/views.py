"""API views: geocode autocomplete, route planning, corridor heatmap."""

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .serializers import HeatmapRequestSerializer, RouteRequestSerializer
from .services.errors import UpstreamError
from .services.geocoding import search_places
from .services.osrm import get_routes
from .services.planner import build_heatmap, plan_routes


def _upstream_failure(exc: UpstreamError) -> Response:
    return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


@api_view(["GET"])
def health(request):
    return Response({"status": "ok"})


@api_view(["GET"])
def geocode(request):
    query = (request.query_params.get("q") or "").strip()
    if len(query) < 3:
        return Response({"results": []})
    try:
        return Response({"results": search_places(query)})
    except UpstreamError as exc:
        return _upstream_failure(exc)


@api_view(["POST"])
def routes(request):
    serializer = RouteRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    try:
        osrm_routes = get_routes(data["origin"], data["destination"])
        result = plan_routes(
            osrm_routes,
            departure=data["departure_iso"],
            load_weight_lb=data["load_weight_lb"],
            interval_miles=data["sample_interval_miles"],
        )
    except UpstreamError as exc:
        return _upstream_failure(exc)
    result["route_count"] = len(result["routes"])
    return Response(result)


@api_view(["POST"])
def heatmap(request):
    serializer = HeatmapRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    try:
        result = build_heatmap(
            data["geometry"],
            departure=data["departure_iso"],
            load_weight_lb=data["load_weight_lb"],
        )
    except UpstreamError as exc:
        return _upstream_failure(exc)
    return Response(result)
