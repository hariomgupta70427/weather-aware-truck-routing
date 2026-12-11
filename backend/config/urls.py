from django.conf import settings
from django.http import FileResponse, Http404
from django.urls import include, path, re_path
from django.views.static import serve


def spa_index(request):
    """Serve the built React app when frontend/dist exists."""
    index = settings.FRONTEND_DIST / "index.html"
    if not index.exists():
        raise Http404("Frontend not built. Run `npm run build` in frontend/.")
    return FileResponse(index.open("rb"), content_type="text/html")


urlpatterns = [
    path("api/", include("routing_api.urls")),
    # Vite build assets (JS/CSS) served straight from frontend/dist, so a
    # single Django service can host the whole app.
    path(
        "assets/<path:path>",
        serve,
        {"document_root": settings.FRONTEND_DIST / "assets"},
    ),
    # SPA fallback for every other non-API route.
    re_path(r"^(?!api/|static/|assets/).*$", spa_index),
]
