"""Django settings for the weather-aware truck routing assessment.

No secrets are required: every upstream API (OSRM, Nominatim, Open-Meteo)
is free and keyless. Environment variables only tune deployment concerns.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"

SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY", "dev-only-insecure-key-change-in-production"
)
DEBUG = os.environ.get(
    "DJANGO_DEBUG", "0" if os.environ.get("VERCEL") else "1"
) == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")
CSRF_TRUSTED_ORIGINS = []
# Render injects the public hostname; trust it without manual config so
# the *.onrender.com domain works on first deploy.
_render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if _render_host:
    ALLOWED_HOSTS.append(_render_host)
    CSRF_TRUSTED_ORIGINS.append(f"https://{_render_host}")
# Vercel serverless (api/index.py): production + preview deployment
# domains, so the app works on first deploy with no dashboard env vars.
if os.environ.get("VERCEL"):
    ALLOWED_HOSTS.append(".vercel.app")
    if os.environ.get("VERCEL_URL"):
        ALLOWED_HOSTS.append(os.environ["VERCEL_URL"])
    CSRF_TRUSTED_ORIGINS.append("https://*.vercel.app")
if not DEBUG:
    # Behind the platform's TLS-terminating proxy (Render / Vercel).
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "routing_api",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# The API is stateless (upstream data + in-memory cache), so no real
# database is needed; sqlite exists only because Django expects one.
# Nothing reads or writes it at runtime (no sessions/admin/auth in the
# request path), and no migrations are needed to serve the API. On
# Vercel the filesystem is read-only apart from /tmp, so point there.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": "/tmp/db.sqlite3" if os.environ.get("VERCEL") else BASE_DIR / "db.sqlite3",
    }
}

# In-process cache: on Vercel this is per function instance, so a cold
# instance re-fetches upstream weather/routes once. Acceptable here —
# upstream calls are free and the repeat-search cache is a latency
# optimisation, not correctness. Redis would be the multi-instance move.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "OPTIONS": {"MAX_ENTRIES": 2000},
    }
}

# Public, read-only, unauthenticated API: allow any origin so the frontend
# can be hosted separately. Restrict this if auth is ever added.
CORS_ALLOW_ALL_ORIGINS = True

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
}

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}
# If the frontend has been built, Django serves it (single-service hosting).
if FRONTEND_DIST.exists():
    STATICFILES_DIRS = [FRONTEND_DIST]

USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
