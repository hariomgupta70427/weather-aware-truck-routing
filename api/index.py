"""Vercel serverless entrypoint for the Django backend.

Vercel's Python runtime auto-detects ``api/*.py`` files and serves the
WSGI ``app`` defined here. ``vercel.json`` rewrites ``/api/*`` to this
function; the React frontend is served as static files from the CDN, so
the whole app is one origin and the frontend's relative ``/api`` calls
just work.

The Django project lives in ``backend/`` (kept separate so the same code
also runs under gunicorn on Render / locally), so add it to ``sys.path``
before importing settings. ``vercel.json`` sets
``functions.includeFiles: backend/**`` so the project code is bundled
into the function.
"""

import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
# Never run with DEBUG on in a deployed function, even if the dashboard
# env vars were not set. Locally (no VERCEL env) settings keep DEBUG on.
if os.environ.get("VERCEL"):
    os.environ.setdefault("DJANGO_DEBUG", "0")

from django.core.wsgi import get_wsgi_application  # noqa: E402

app = get_wsgi_application()
# Conventional alias; Vercel looks for ``app``, other WSGI servers for
# ``application``.
application = app
