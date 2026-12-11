# Weather-Aware Truck Routing

A React + Django web app that helps a truck driver choose the safest route
based on **weather, load weight, and travel time** — built for the Spotter AI
full-stack assessment.

Enter an origin, destination, departure time, and load weight. The app
generates 3 route options, samples the weather every 10/25/50 miles **at the
time the truck will actually be there**, classifies each checkpoint with the
spec's risk and load rules, recommends the safest route (with reasons), and
shows everything on a map with a 0–48 hour corridor weather heatmap.
Routes are named by their main highways (e.g. "Via I-80 & I-76", derived
from OSRM road refs), and a checkpoint table view (per-route tabs, risk
reason per checkpoint, CSV export) sits next to the map.

**No API keys anywhere.** Routing, geocoding, and weather all come from free,
keyless public APIs, so the app runs for anyone who clones it.

## How it works

```
Browser (React + Leaflet)
   │  POST /api/routes {origin, destination, departure, load, interval}
   ▼
Django REST API
   ├─ OSRM (router.project-osrm.org) ── up to 3 routes, full geometry +
   │                                    per-segment distance/duration
   │                                    annotations
   ├─ Checkpoint sampling ──────────── every N miles, position + ETA by
   │                                    interpolating inside road segments
   ├─ Open-Meteo (api.open-meteo.com) ─ hourly wind/rain/snow, batched for
   │                                    all checkpoints, at each ETA
   │   └─ fallback: MET Norway ─────── if Open-Meteo rate-limits (see below)
   ├─ Risk classification ──────────── spec tables + load rules, unit-tested
   └─ Recommendation ───────────────── fewest No-Travel → Severe → High
                                        miles → lowest avg risk → fastest
```

### Routing: getting 3 real options

OSRM's `alternatives=3` often returns only 1–2 routes (Chicago→Denver
returns 2; Seattle→Portland returns 1). When that happens, the backend
generates the remaining options by routing via an intermediate corridor
waypoint offset perpendicular from the main route's midpoint — the way a
dispatcher would sketch an alternate corridor. Candidates must be genuinely
distinct (distance/midpoint checks) and no more than 60% longer than the
main route. Every route is tagged `route_source: "alternative" | "waypoint"`
and the UI discloses when a waypoint route was generated. All options are
real, drivable routes from the routing API.

### Checkpoints and ETAs

OSRM annotations give distance and duration for every geometry segment, so
we build cumulative miles/seconds at each vertex and locate a checkpoint
every N miles by linear interpolation inside its segment. ETAs therefore
respect real road speeds (slow city segments vs fast highway) instead of
assuming one average speed. The miles attributed to a checkpoint's risk are
the distance to the next checkpoint, so risk miles always sum to the route
distance. Display geometry is Douglas–Peucker simplified (~10k vertices →
~200); checkpoint maths always uses the full geometry.

### Weather

All checkpoints across all routes are fetched in batched Open-Meteo requests
(comma-separated coordinates, chunked at 50, duplicates removed), for the
forecast hour nearest each checkpoint's ETA. We request mph/inches but
convert from the response's `hourly_units` block rather than trusting it —
snowfall has historically come back in cm even when rain is in inches, and
silently misreading that would corrupt every risk call.

Open-Meteo's free tier has a per-IP daily limit; a hosted demo can share an
IP with other tenants and hit it through no fault of its own. So if
Open-Meteo fails, the backend automatically falls back to **MET Norway's**
locationforecast API (also free/keyless) and reports
`weather_source: "met-norway"` in the response; the UI discloses it. MET
Norway reports total precipitation rather than rain vs snow, so in fallback
mode precipitation is split by air temperature (≤1 °C counts as snow at a
10:1 snow-to-water ratio) — an estimate, labelled as such.

### Risk rules (exactly as specified)

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind | <25 mph | 25–34 | 35–44 | 45–54 | ≥55 mph |
| Rain | <0.10 | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | >1.00 in/hr |
| Snow | <0.5 | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | >3.0 in/hr |

Load rules: ≥55 mph is No Travel for any load; 45–54 mph with >30,000 lb is
No Travel; 35–44 mph with >40,000 lb is Severe. A checkpoint's risk is the
worst of the three conditions, then load rules apply. Fractional wind speeds
use half-open bands ([25, 35) is Moderate, etc.); rain/snow No Travel is
strictly above the Severe ceiling. Every boundary is unit-tested.

### Recommendation

Lexicographic, safest first: fewest **No-Travel** miles (a safety floor —
the spec lists Severe first, but a route you must not drive cannot win),
then the spec's order: fewest Severe miles, fewest High miles, lowest
distance-weighted average risk (Low=0 … No Travel=4), shortest travel time.
The API returns plain-English reasons, and only claims that are actually
true of the winning route.

### Heatmap

`POST /api/heatmap` samples points along the selected route plus
perpendicular offsets either side (a corridor band, ~110 points), fetches
hourly weather for each, and returns 49 hourly values per point (departure
hour +0…48) in one ~115 KB payload: classified risk plus the raw
wind/rain/snow. The frontend slider/play button then scrubs through time
entirely client-side — no refetch per tick — and a Risk / Wind / Rain /
Snow toggle re-colours the corridor by that metric's own spec band.

## API

| Endpoint | Description |
|---|---|
| `GET /api/health` | `{"status": "ok"}` |
| `GET /api/geocode?q=Chicago` | Place autocomplete (Nominatim proxy, cached) |
| `POST /api/routes` | `{origin{lat,lng,label}, destination{...}, departure_iso, load_weight_lb, sample_interval_miles}` → routes with geometry, checkpoints (ETA, wind/rain/snow, risk, risk reason, segment miles), route `name` (main highways), summaries, `recommended_route_index`, `recommendation_reasons`, `weather_source` |
| `POST /api/heatmap` | `{geometry, departure_iso, load_weight_lb}` → `{hours[49], points[{lat,lng,intensities[49],risk_scores[49],wind_mph[49],rain_in_hr[49],snow_in_hr[49]}]}` |

Departure must be within the forecast window (past 7 days to next 15 days);
outside it the API returns a clear 400 instead of classifying stale data.
Upstream failures return 502 with a user-safe message.

## Run locally

Backend (Django, port 8000):

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Frontend (React + Vite, port 5173, proxies `/api` to Django):

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 — the Chicago → Denver example runs automatically.

Single-service mode: `npm run build` in `frontend/`, then Django serves the
built app and API from one process (`manage.py runserver`, or gunicorn
`config.wsgi` in production). For split hosting, build the frontend with
`VITE_API_BASE_URL=https://your-backend` set.

## Deploy

### Vercel (primary — no idle sleep)

`vercel.json` + `api/index.py` are included. Import the repo in Vercel
(**Add New → Project**, framework preset **Other**, root directory `./` —
the committed `vercel.json` supplies the rest) and deploy; no
environment variables are required. How it fits together:

- **Frontend**: `cd frontend && npm ci && npm run build`, served as
  static files from `frontend/dist` on Vercel's CDN.
- **Backend**: Django runs as a Python serverless function
  (`api/index.py` exposes the WSGI app; `functions.includeFiles` bundles
  `backend/**`). Rewrites send `/api/*` to the function and everything
  else to the SPA, so the frontend's relative `/api` calls are
  same-origin.
- **Dependencies**: Vercel installs the root `requirements.txt`, which
  mirrors `backend/requirements.txt` — keep the two in sync.
  `.python-version` pins Python 3.12.
- **Settings**: with the `VERCEL` env var present, Django defaults
  `DEBUG` off, trusts `.vercel.app` hosts/CSRF origins, and points the
  (unused) sqlite file at `/tmp`. Optionally set `DJANGO_SECRET_KEY` in
  the dashboard; nothing in the API uses sessions or signing, so it is
  not required.
- **Limits**: function `maxDuration` is set to 60s (the Hobby-plan
  ceiling) because the routes endpoint can take ~15–20s when the
  weather fallback path is exercised; a warm search is ~2–6s. Unlike a
  sleeping free-tier dyno, there is no 30–60s wake-up — a cold function
  instance adds well under a second. The in-process cache is per
  instance, so a cold instance re-fetches upstream data once.

### Render (fallback, single service)

A `render.yaml` Blueprint and `build.sh` are included. On Render:
**New → Blueprint**, point it at this repo, and deploy. The build installs
Python dependencies, builds the React frontend (`npm ci && npm run build`),
and collects static files; the start command runs gunicorn
(`config.wsgi`) bound to `$PORT`. Environment: `DJANGO_DEBUG=0`,
`DJANGO_SECRET_KEY` auto-generated by the Blueprint, Python 3.12 and
Node 20 pinned. `ALLOWED_HOSTS` picks up Render's
`RENDER_EXTERNAL_HOSTNAME` automatically, static files are served by
WhiteNoise, and `/api/health` is the health check. Free-tier note: the
service sleeps when idle, so the first request after a nap takes ~30–60s;
warm it with one search before demoing. No database or API keys are
needed on either platform.

## Tests

```bash
cd backend
.venv/bin/python manage.py test routing_api
```

40 tests: every risk threshold boundary and load rule, checkpoint sampling
(segment-speed ETAs, segment-miles summing), summaries, recommendation
(including "a No-Travel route never wins"), heatmap corridor sampling,
weather unit conversion (including the snowfall-cm trap), MET Norway
fallback normalization, risk explanations, highway route naming, heatmap
metric payloads, and API wiring with upstreams mocked.

## Assumptions and limitations

- **Forecast window**: weather exists only ~15 days out; departures outside
  the window are rejected with an explanation.
- **Nearest forecast hour**: checkpoint weather is the hourly forecast
  nearest its ETA (no interpolation between hours).
- **ETAs are driving time only** — no rest stops, fuel stops, or traffic.
  OSRM durations are free-flow estimates.
- **Waypoint routes** are generated only when OSRM returns fewer than 3
  alternatives, and are disclosed in the UI.
- **MET Norway fallback** rain/snow split is temperature-estimated (above).
- **Caching** is in-process (Django LocMem): geocoding 24h, routes 1h,
  weather 15min. A multi-instance deployment would move this to Redis.
- Public OSRM/Nominatim/Open-Meteo endpoints are demo-grade infrastructure;
  production would self-host OSRM and use a contracted weather provider.
  The service layer (`backend/routing_api/services/`) isolates each upstream
  so swapping providers touches one file each.

## Project layout

```
backend/
  config/                 Django settings/URLs (serves built frontend too)
  routing_api/
    views.py              geocode / routes / heatmap endpoints
    serializers.py        request validation (incl. forecast window)
    services/
      osrm.py             routing + waypoint top-up to 3 options
      geocoding.py        Nominatim proxy
      weather.py          Open-Meteo + MET Norway fallback, unit conversion
      planner.py          sampling, summaries, recommendation, heatmap
      risk.py             spec risk/load rules (pure, heavily tested)
    tests/                40 tests
frontend/
  src/
    App.jsx               layout, search state, heatmap controls
    components/           PlaceInput, RouteCard, MapView, CheckpointTable
    lib/                  API client, formatting, risk/route colours
api/index.py              Vercel serverless entrypoint (Django WSGI app)
vercel.json               Vercel build/rewrites/function config
render.yaml, build.sh     Render fallback deploy
```
