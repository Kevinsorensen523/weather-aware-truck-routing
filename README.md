# Weather-Aware Truck Routing

Skyhaul compares three distinct driving routes using the truck's load, departure
time and expected weather at each checkpoint. The React and Leaflet planner
shows the route ranking from Django REST Framework and a separate hourly
forecast for the trip corridor. See [AGENT_LOG.md](AGENT_LOG.md) for the handoff.

**Live demo:** https://skyhaul.kevinsorensen523.my.id

---

## 1. How it works

```
POST /api/routes/plan/
  │
  ├─ geocoding.py  "Chicago, IL" ──► lat/lon        (Nominatim; "lat,lon" input skips it)
  ├─ osrm.py       origin→destination ──► ≤3 routes (geometry, per-step distance and
  │                duration, roads grouped by route number, e.g. I-70 mi 5–601)
  ├─ geo_utils.py  checkpoint every 10/25/50 mi along the road geometry
  ├─ trip_timeline.py  ETA at each mile: per-road speed, 65 mph truck cap,
  │                    FMCSA rest stops (30 min after 8 h, 10 h after 11 h driving),
  │                    plus any 10-h rests the driver chose (`rest_plan`)
  ├─ weather.py    Open-Meteo hourly forecast at each checkpoint's ETA
  │                + a corridor forecast for the heatmap (0–48 h, longer for long trips, max 120 h)
  ├─ alerts.py     active NWS alerts along each route (fetched in parallel; supplementary)
  ├─ risk_engine.py  wind/rain/snow → risk level, load override,
  │                  miles per risk level, route ranking
  ├─ departures.py  re-ranks the routes for departures +3/+6/+12/+24 h (no extra calls)
  ├─ wait_advice.py  wait or detour? flags a shorter route that, after waiting 1–24 h,
  │                  arrives ≥1 h sooner with no more risk (never changes the ranking)
  └─ planner.py    assembles the JSON response (views.py only validates and delegates)
```

### External services

All are free public services; none needs an API key.

| Service | Used for | Where | Cache |
|---|---|---|---|
| [OSRM](https://router.project-osrm.org) demo server | Route alternatives and via-point routes, with per-step distance, duration and road names | `osrm.py`, `route_search.py` | 15 min |
| [Open-Meteo](https://open-meteo.com) forecast API | Hourly wind, gusts, rain, showers and snowfall at each checkpoint and for the heatmap | `weather.py` | 30 min |
| [Nominatim](https://nominatim.openstreetmap.org) (OpenStreetMap) | Typed place names to coordinates | `geocoding.py` | 24 h |
| [Photon](https://photon.komoot.io) (Komoot) | US place suggestions while typing | `places.py` | 24 h |
| [NWS API](https://api.weather.gov) | Active official weather alerts along each route (shown, not ranked) | `alerts.py` | 10 min |
| [OpenStreetMap tiles](https://tile.openstreetmap.org) | Map background in the browser | `TripMap.jsx` | browser |

Every base URL can be changed through an environment variable (see Setup).

| Path | Purpose |
|---|---|
| `frontend/src/main.jsx` | Planner state, theme and risk guide |
| `frontend/src/TripForm.jsx`, `PlaceField.jsx`, `places.js` | Trip inputs and US place suggestions |
| `frontend/src/Routes.jsx`, `Checkpoints.jsx` | Route comparison, risk strips and accessible arrival forecasts |
| `frontend/src/TripDetails.jsx` | Departure-time options, NWS alerts, when to avoid, trip timing with rest stops, and the road list |
| `frontend/src/avoid.js` | "When to avoid" windows: stretches and hours forecast at High or worse, from the heatmap |
| `frontend/src/timeZone.js` | The chosen US time zone (Pacific, Mountain, Central, Eastern): reading the departure and showing every time |
| `frontend/src/TripMap.jsx`, `Forecast.jsx` | Leaflet routes, checkpoints, navigation and forecast controls |
| `frontend/src/HeatmapLayer.js` | Canvas overlay with reusable risk gradients |
| `frontend/src/planning.js` | Request mapping and hourly forecast preparation |
| `frontend/src/sample.js` | Illustrative trip for repeatable UI checks |
| `backend/config/` | `settings.py` (configured through environment variables), `urls.py`, `wsgi.py` |
| `backend/routing/serializers.py` | Request validation |
| `backend/routing/views.py` | Thin controllers |
| `backend/routing/exceptions.py` | Domain errors and the API-wide error envelope |
| `backend/routing/services/geocoding.py` | Nominatim lookup, 24 h cache (failed lookups are not cached) |
| `backend/routing/services/places.py` | Autocomplete via Photon (US only, de-duplicated, prefix and city matches first), 24 h cache |
| `backend/routing/services/osrm.py` | Up to 3 route alternatives and via-point routes, 15 min cache |
| `backend/routing/services/route_search.py` | Picks exactly three distinct routes (alternatives plus a bounded via-point search) |
| `backend/routing/services/weather.py` | Open-Meteo, batches of 50 points per request, 30 min cache |
| `backend/routing/services/geo_utils.py` | Haversine distance, checkpoint sampling, ETA |
| `backend/routing/services/risk_engine.py` | Pure risk rules, segment-mile aggregation, ranking |
| `backend/routing/services/planner.py` | Orchestration |
| `backend/routing/services/http.py` | Shared GET helper: timeout, User-Agent, error mapping, cache |
| `backend/tests/` | `test_risk_engine.py`, `test_geo_utils.py`, `test_api.py`, `test_services.py` |

---

## 2. Setup

### Quick start with Docker (one command)

Requirements: Docker with Compose v2, and internet access for the public
routing, geocoding and weather services.

```bash
docker compose up --build
```

Open <http://localhost:8080>. The UI is at `/` and the API at `/api/`
(for example <http://localhost:8080/api/health/>). Set `APP_PORT=9000` to use
another port. To open it from another device, add that address to the allowed
hosts, for example `DJANGO_ALLOWED_HOSTS=backend,localhost,192.168.1.20 docker compose up --build`.
Stop with `Ctrl+C`, then `docker compose down`.

| Service | Image | Role |
|---|---|---|
| `frontend` | `frontend/Dockerfile` (Node build, then Nginx) | Serves the built app on port 80 inside the network and proxies `/api/` to the backend |
| `backend` | `backend/Dockerfile` (Python 3.12, gunicorn) | Django API on port 8000, `DJANGO_DEBUG=false`, runs as a non-root user |
| `redis` | `redis:7-alpine` | Shared cache and throttle counters (`REDIS_URL`) |

The compose file uses a placeholder secret key for local review; export
`DJANGO_SECRET_KEY` to override it. The live test server does not use Docker
(see section 9).

### Manual setup

Requirements: Python 3.11 or later, and internet access for the live API (the tests need none).

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # local settings, including DJANGO_DEBUG=true
python manage.py runserver 8000
```

`DJANGO_DEBUG` defaults to `false`. Without `backend/.env` (or exported
variables) Django refuses to start, because a production-mode server needs
`DJANGO_SECRET_KEY`. Settings read `backend/.env` automatically; variables
already exported in the shell take precedence. `.env` is git-ignored.

Leave Django running. In another terminal at the repository root, use Node.js 22.12 or newer and npm.

```bash
cd frontend
npm ci
npm run dev
```

Open [the planner](http://127.0.0.1:5173/). Vite forwards `/api/` to
`http://127.0.0.1:8000`. A production host must forward that path to Django
and serve the built files from `frontend/dist/`. The basemap uses OpenStreetMap
tiles and requires internet access. The first screen shows a short loader, then
asks for a trip; it never shows sample data on its own. **View sample trip**
loads an example with illustrative geometry and weather, labelled as a sample. **Compare routes** always requests a fresh plan from
Django, which may use its upstream caches.

Run `npm test` and `npm run build` in `frontend/` to check the client contract,
forecast frames and production bundle.

To run the browser suite locally, start in `frontend/` with the dependencies
installed. The tests start a temporary Vite server on port 4197 and use
mocked responses for map tiles, place suggestions and planning.

```bash
npx playwright install chromium
npm run test:e2e
```

The frontend CI job runs this suite after the production build. Use the manual
browser checks in Step 8 for live provider integration.

Configuration comes from environment variables or `backend/.env` (see
`backend/.env.example`). Only `DJANGO_SECRET_KEY` is required, and only while
`DJANGO_DEBUG` is `false`. Boolean values must be `true`/`false` (also
`1`/`0`, `yes`/`no`, `on`/`off`); anything else stops startup with an error.

| Variable | Default | Notes |
|---|---|---|
| `DJANGO_DEBUG` | `false` | Set `true` only for local development (`.env.example` does) |
| `DJANGO_SECRET_KEY` | none; random per process when debugging | **Required** when `DJANGO_DEBUG=false` |
| `REDIS_URL` | unset | Optional `redis://`, `rediss://` or `unix://` URL. Shares the response cache and throttle counters across workers and servers. Unset means per-process memory |
| `LOG_LEVEL` | `INFO` | Level for the `routing` logger |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,testserver` | |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Vite dev server |
| `API_THROTTLE_RATE` | `30/min` | Per client IP |
| `NUM_PROXIES` | `0` | Number of trusted reverse proxies; `0` ignores `X-Forwarded-For` |
| `HTTP_TIMEOUT_SECONDS` | `10` | Timeout for each upstream call |
| `GEOCODING_COUNTRY_CODES` | `us` | Empty means worldwide |
| `WEATHER_MAX_CONCURRENCY` | `4` | Maximum parallel Open-Meteo requests per plan |
| `MAX_CHECKPOINTS_PER_ROUTE` | `300` | Above this, the plan returns 422 `too_many_checkpoints` (about 3,000 mi at 10 mi) |
| `PLACES_THROTTLE_RATE` | `60/min` | Autocomplete limit per client IP, separate from route planning |
| `HTTP_USER_AGENT` | `weather-aware-truck-routing/1.0` | Sent to every upstream service |
| `APP_COMMIT` | read from `.git` | Commit shown in `/api/health/` and the header; set it where there is no git checkout |
| `TRUCK_MAX_SPEED_MPH` | `65` | ETAs slow any faster stretch of the car-profile route to this speed |
| `ALERTS_ENABLED` | `true` | Look up active NWS alerts along each route; `false` skips the calls |
| `ALERTS_TIMEOUT_SECONDS` | `5` | Timeout for each NWS call (a failure never fails the plan) |
| `ALERTS_MAX_CONCURRENCY` | `6` | Maximum parallel NWS requests per plan |
| `GEOCODING_BASE_URL`, `PLACES_BASE_URL`, `OSRM_BASE_URL`, `OPEN_METEO_BASE_URL`, `NWS_BASE_URL` | public servers | |

---

## 3. Testing guide

Work through these steps in order. Each step shows what to run and the output
to expect.

### Step 1: Automated test suite (offline)

```bash
cd backend && source .venv/bin/activate
pytest
```

Expected:

```
tests/test_api.py ..........................................             [ 14%]
tests/test_env.py ......................                                 [ 21%]
tests/test_geo_utils.py ...................                              [ 27%]
tests/test_performance.py ........                                       [ 30%]
tests/test_places.py ...........................                         [ 39%]
tests/test_risk_engine.py .............................................. [ 54%]
tests/test_services.py ......................................            [ 85%]
tests/test_storm_replay.py ....                                          [ 87%]
tests/test_timeline_departures_alerts.py ............................... [ 97%]
tests/test_version.py .....                                              [100%]

============================= 299 passed in 1.06s ==============================
```

Tests run with `DJANGO_DEBUG=false` and a fixed test-only secret key, set in
`pytest.ini` through `pytest-env`, so no `.env` file is needed.

Coverage:

```bash
pytest --cov=routing --cov-report=term-missing
```

Expected: `TOTAL ... 96%`.

The suite covers:

| File | Proves |
|---|---|
| `test_risk_engine.py` | Every threshold and boundary for wind, rain and snow. Strict load cutoffs (30,000 vs 30,000.5 lb, 40,000 vs 40,000.5 lb). Overall risk is the highest condition. Segment-mile aggregation. Average risk. Each ranking criterion, including the case where average risk and Moderate miles disagree and the duration tie-break. Eligibility. The deciding criterion. |
| `test_geo_utils.py` | Haversine distance (NYC→LA ≈ 2,445 mi). Checkpoints at 10, 25 and 50 mi, including origin and destination. Interpolation. ETA. |
| `test_timeline_departures_alerts.py` | ETAs from per-road speeds, 65 mph truck cap, 30-min break after 8 h and 10-h rest after 11 h of driving, road grouping, departure-time advice (earliest strictly safer time wins), NWS alerts (mile ranges, shared points fetched once, 404 outside coverage, outage reported as `unavailable`), and the new plan response fields. |
| `test_storm_replay.py` | The rules on real data: the 2026-03-12 wind storm on I-80 in Wyoming (route and archived forecast in `fixtures/storm_2026_03_12.json`). Arlington and Elk Mountain (miles 75–100) are Severe from 45–54 mph sustained wind with 78 mph gusts. A 35,000 lb load turns those miles into No Travel and leaves no recommendation. Leaving 3 h later meets 55 mph or more (No Travel). The advice is to leave 12 h later. |
| `test_version.py` | The version file and the commit read from `.git` or `APP_COMMIT`. |
| `test_api.py` | Envelope and response shape, including `average_risk` and the advisory reason. A heavy load in high wind gives No Travel and the other route is recommended. A light load in the same wind gives Severe. All routes blocked gives no recommendation. Heatmap covers 0–48 h, and a long trip's heatmap reaches its arrival. Validation errors. 404, 422, 502 and 504 mapping. Caching. Throttle key cannot be spoofed. |
| `test_services.py` | Parsing for Nominatim, OSRM and Open-Meteo. Batching. Null handling. Timeout and connection errors. Every advisory sentence. Log fingerprints and coordinate comparison. |
| `test_places.py` | Autocomplete: US filtering, de-duplication, ranking, caching, validation and throttling. |
| `test_performance.py` | Parallel weather batches (order, bounded concurrency, failure) and the checkpoint cap. |
| `test_env.py` | DEBUG off by default, strict booleans, `REDIS_URL` cache selection, `.env` loading. |

**Why live plans usually read Low.** The bands use sustained wind, not gusts.
Even on the exposed stretch of I-80 near Arlington, WY, the archived hourly
forecast reached 45 mph in about 22 hours over 13 months. The storm replay is how the
High, Severe and No Travel paths are tested on real weather. Every request
the planner sends must match a recorded one; if the sampling or timing model
changes, re-record with `DJANGO_DEBUG=true python tests/fixtures/record_storm_replay.py`
(needs internet).

To run one group, for example: `pytest tests/test_risk_engine.py -k LoadOverride -v`.

### Step 2: Start the server

```bash
python manage.py runserver 8000
```

Expected: `Starting development server at http://127.0.0.1:8000/`

### Step 3: Health check

```bash
curl -s localhost:8000/api/health/
```

Expected:

```json
{"success":true,"data":{"status":"ok","version":"1.2.0","commit":"2852b6c"},"error":null}
```

`version` comes from `backend/VERSION`; `commit` is the deployed git commit
(`unknown` without a git checkout, e.g. in Docker, unless `APP_COMMIT` is set).

### Step 4: Plan a route (live, real weather)

```bash
DEP=$(date -u -v+2H +%Y-%m-%dT%H:00:00Z)          # Linux: date -u -d '+2 hour' +%Y-%m-%dT%H:00:00Z
curl -s -X POST localhost:8000/api/routes/plan/ \
  -H 'Content-Type: application/json' \
  -d "{\"origin\":\"Chicago, IL\",\"destination\":\"Denver, CO\",
       \"departure_datetime\":\"$DEP\",\"load_weight_lb\":42000,
       \"sampling_interval_miles\":25}" | python3 -m json.tool
```

The call takes about 2–10 s. A repeat of the same call within 15 minutes is
answered from cache almost instantly. Values depend on the live forecast. This
is the output from a real run on 2026-12-19:

```text
advisory: "Route A is recommended: ties on Severe miles, High miles and average risk;
           shortest travel time (17.8 h vs 19.9 h on Route B)."
Route A  rank 1  recommended  1004.35 mi  17.77 h  max Low  avg 0.0  42 checkpoints
Route B  rank 2               1113.34 mi  19.90 h  max Low  avg 0.0  46 checkpoints
```

Abridged shape of the response:

```json
{
  "success": true,
  "error": null,
  "data": {
    "request": {
      "origin": {"query": "Chicago, IL", "name": "Chicago, Cook County, Illinois, United States",
                 "lat": 41.8755616, "lon": -87.6244212},
      "destination": {"...": "..."},
      "departure_datetime": "2026-12-19T06:00:00Z",
      "load_weight_lb": 42000.0,
      "sampling_interval_miles": 25,
      "rest_breaks": true,
      "rest_plan": null
    },
    "recommended_route_id": 0,
    "advisory": "Route A is recommended: ties on Severe miles, High miles and average risk; shortest travel time (17.8 h vs 19.9 h on Route B).",
    "risk_levels": [{"level": 0, "label": "Low"}, "...", {"level": 4, "label": "No Travel"}],
    "departure_options": [{"offset_hours": 0, "departure_datetime": "2026-12-19T06:00:00Z",
                           "route_id": 0, "label": "Route A", "is_eligible": true, "is_best": true,
                           "max_risk_level": {"level": 0, "label": "Low"}, "average_risk": 0.0,
                           "severe_miles": 0.0, "high_miles": 0.0, "no_travel_miles": 0.0,
                           "arrival_eta": "2026-12-19T23:46:28Z"},
                          "... +3, +6, +12 and +24 h"],
    "departure_advice": "Departing at the requested time is already the safest of the times checked (+3 h, +6 h, +12 h, +24 h).",
    "wait_option": null,
    "alerts_status": "ok",
    "timing_model": {"truck_max_speed_mph": 65.0, "rest_breaks": true},
    "routes": [{
      "route_id": 0, "label": "Route A", "rank": 1,
      "is_recommended": true, "is_travelable": true,
      "summary": "I-80 · I-76", "distance_miles": 1004.35,
      "duration_seconds": 63968, "duration_hours": 17.77,
      "driving_hours": 16.77, "osrm_duration_hours": 15.9,
      "extra_hours_vs_fastest": 0.0, "is_long_detour": false,
      "arrival_eta": "2026-12-19T22:46:28Z",
      "max_risk_level": {"level": 0, "label": "Low"},
      "average_risk": 0.0,
      "segment_miles": {"Low": 1002.33, "Moderate": 0.0, "High": 0.0,
                        "Severe": 0.0, "No Travel": 0.0, "Unknown": 0.0},
      "geometry": [[41.87556, -87.62442], "..."],
      "checkpoints": [{
        "index": 3, "lat": 41.90554, "lon": -88.98648, "mile": 75.0,
        "eta": "2026-12-19T06:19:47Z",
        "road": "I-88", "speed_mph": 55.9, "driving_hours": 1.33, "elapsed_hours": 1.33,
        "weather": {"wind_mph": 0.9, "gust_mph": 4.3, "rain_in_hr": 0.0, "snow_in_hr": 0.0,
                    "forecast_time": "2026-12-19T06:00:00Z", "forecast_offset_minutes": -20},
        "risk": {"overall": {"level": 0, "label": "Low"},
                 "wind": {"level": 0, "label": "Low"},
                 "rain": {"level": 0, "label": "Low"},
                 "snow": {"level": 0, "label": "Low"},
                 "drivers": []}
      }],
      "roads": [{"road": "I-88", "names": ["Ronald Reagan Memorial Tollway"],
                 "from_mile": 14.7, "to_mile": 155.4, "miles": 140.7}, "..."],
      "rest_stops": [{"kind": "break", "mile": 432.3, "lat": 41.2, "lon": -96.1, "road": "I-80",
                      "starts": "2026-12-19T14:00:00Z", "ends": "2026-12-19T14:30:00Z",
                      "duration_hours": 0.5, "planned": false}, "..."],
      "alerts": [{"id": "urn:oid:...", "event": "High Wind Warning", "severity": "Severe",
                  "headline": "High Wind Warning issued ...", "area": "South Laramie Range",
                  "starts": "...", "ends": "...", "from_mile": 975.0, "to_mile": 1050.0}],
      "heatmap": {
        "hour_offsets": [0, 1, "...", 48],
        "hours": ["2026-12-19T06:00:00Z", "..."],
        "points": [{"lat": 41.87556, "lon": -87.62442, "mile": 0.0}, "... up to 30"],
        "risk": [[0, 0, 1, "... 49 values"], "... one row per point"]
      }
    }]
  }
}
```

Checklist for the response:

- [ ] `routes` has 1–3 items, sorted by `rank` (1 = safest).
- [ ] Checkpoint `mile` values step by the chosen interval (0, 25, 50, …), and the last one is the destination.
- [ ] Each checkpoint's `eta` increases along the route, and `forecast_time` is the hour nearest to that `eta`.
- [ ] `segment_miles` adds up to roughly the route length.
- [ ] `forecast_offset_minutes` is between −30 and 30 for every checkpoint with weather.
- [ ] On a trip longer than 8 h of driving, `rest_stops` lists a 30-min `break`; past 11 h, a 10-h `rest`.
- [ ] `roads` runs in driving order and its mile ranges line up with the checkpoint miles.
- [ ] `departure_options` has 5 items (+0, +3, +6, +12, +24 h) and exactly one has `is_best: true`.
- [ ] Exactly one route has `extra_hours_vs_fastest: 0`; `is_long_detour` is true only above 1.25× the fastest trip time.
- [ ] `wait_option` is `null` or names a non-recommended route whose `arrival_eta` is earlier than the recommended route's.
- [ ] `heatmap.risk` has one row per point and one column per hour in `hour_offsets`: 0–48 for trips up to 48 h. Longer trips get enough hours to reach the slowest arrival, rounded up to 6 h, with a maximum of 120.

### Step 5: Check the load-weight override

Repeat Step 4 on a windy day (or with a place currently forecast at 45–54 mph
wind), first with `load_weight_lb: 30000` and then with `30001`.

Expected: the windy checkpoints change from **Severe** to **No Travel**. If
every route is affected, `recommended_route_id` becomes `null`. The mocked test
`test_heavy_load_in_high_wind_avoids_windy_route` checks this case without
depending on the real weather.

### Step 6: Validation errors (HTTP 400)

```bash
curl -s -X POST localhost:8000/api/routes/plan/ -H 'Content-Type: application/json' \
  -d '{"origin":"Chicago, IL","destination":"St. Louis, MO",
       "departure_datetime":"2020-01-01T08:00:00Z","load_weight_lb":95000,
       "sampling_interval_miles":15}'
```

Expected:

```json
{"success":false,"data":null,"error":{"code":"validation_error","message":"Invalid request.",
 "details":{"departure_datetime":["Departure time cannot be in the past."],
            "load_weight_lb":["Ensure this value is less than or equal to 80000."],
            "sampling_interval_miles":["\"15\" is not a valid choice."]}}}
```

### Step 7: Other errors

| Try | Expected HTTP | `error.code` |
|---|---|---|
| `"origin":"Qwxzzy Nowhereville"` | 422 | `location_not_found`, with `details.origin` |
| Origin same as destination | 400 | `validation_error` (`non_field_errors`) |
| `GET /api/routes/plan/` | 405 | `method_not_allowed` |
| `GET /api/nope/` | 404 | `not_found` |
| More than 30 requests/min | 429 | `throttled` |
| Upstream down or timing out | 502 / 504 | `upstream_unavailable` / `upstream_timeout` |

### Step 8 — Check the planner in a browser

1. Open the planner. A loader appears briefly, then the panel reads **Plan a
   weather-aware truck trip** with no routes on the map. Choose **View sample
   trip**: a gold note says the weather is illustrative. Route A should be recommended with zero Severe and High miles.
   Select Route B. Its line thickens while A retains the recommendation.
2. Click the red checkpoint on Route C at mile 400. Expect Severe risk,
   a local ETA, 50 mph wind, 0.27 in/hr rain and 0 in/hr snow.
3. Move the forecast from 0h to 48h. The colored overlay changes.
   Checkpoint dots, popups and rankings still describe the original arrival times.
4. Select **Edit trip** or **New trip**. Click an empty location field: before
   you type, it lists your recent places (kept in this browser) and popular
   truck hubs, with no API call. One or two letters filter that list (for
   example `wy` gives Cheyenne and Rock Springs). Type at least three letters in either
   location field. Use the arrow keys and Enter to select a US suggestion,
   or press Escape and submit free text. A selected place sends its full
   coordinates. Editing the label clears the selection.
   Choose a departure within the next seven days and click **Compare routes**.
   The departure is read in the US time zone chosen in the form (Central by
   default, see item 15) and sent to the API as UTC. Check all available cards and the
   recommendation explanation. A live plan always shows three distinct routes.
   When only one road corridor is reasonable (for example Cheyenne to Rock
   Springs, I-80 only), the planner answers 422 `insufficient_distinct_routes`
   instead of inventing detours.
5. Submit identical locations. Expect a validation message and no old recommendation.
6. Check the trip details. To keep the panel short, the route cards come first,
   and **Schedule**, **Roads** and **Departure time** start folded to a one-line
   summary (for example "10h 19m driving + 0h 30m in 1 stop"). Click a summary
   to open it. **Departure time**, below the cards, lists
   the requested time and +3/+6/+12/+24 h with the worst risk of the best route
   and its arrival time; a strictly safer later time is highlighted with
   **Plan this**. **Schedule** reads like the driver's day: depart, drive,
   each stop with the time the truck moves again, then arrive (the sample's
   Route A takes a 30-min break at mile 468 on I-70), and the stops appear on
   the map as `30m` and `10h` pills. On a live plan, **Choose where to rest
   10 h** picks a checkpoint for a 10-h rest; the trip is planned again with
   the new ETAs and weather, the stop reads "your choice" and its × removes
   it. A route that takes more than 1.25× the fastest one shows a gold
   `+14h 1m`-style badge. **Roads** lists the main roads in driving order;
   click I-70 to highlight it on the map. Route C shows an illustrative NWS
   **High Wind Warning** for miles 300–450.
7. Move the forecast slider: the truck glides along the road to the new hour
   and its label shows the mile and road. On Route C at +14h the label reads
   **10-h rest**, and the truck stays put until the rest ends.
8. Open a checkpoint: it shows the road, speed, driving time so far and which
   forecast hour was used for its ETA (for example "Forecast for 5:00 PM
   (nearest hour to the 4:42 PM ETA)").
9. Enter two different unknown locations as free text. Submit the trip and
   check that only Origin receives focus and an error. Correct Origin and
   submit again. Destination should now receive focus and its own error.
   Close the form and choose **Load sample** to restore the example.
10. Choose **Follow truck** (the arrow under the zoom buttons). The map zooms
    in and keeps the truck centred as the slider or **Play** moves it. The
    **Driver view** panel shows the current road and mile, the next road, the
    next checkpoint (risk, wind, ETA), the next rest stop, and the miles left
    with the arrival time. On the sample's Route A at +5h it reads "I-70 ·
    mile 292" and "30-min break in 175 mi". Dragging the map, **Fit all
    routes** or the panel's close button ends follow mode. The view is
    simulated from the plan's ETAs; it is not GPS navigation.
11. Plan a trip longer than 48 h (for example Chicago, IL → Seattle, WA). The
    slider runs to the arrival (0–72 h for that trip), so the truck can be
    followed all the way.
12. Refresh the page while a trip is shown. The same trip and routes come back
    without a new request. A new tab still opens on the first screen.
13. Open **Risk guide** and choose **Run rules check**. Expect "All 35 checks
    pass", with each recommendation criterion deciding its own case.
14. Plan a trip with suggested places and choose **Copy link**. Check that the
    URL includes both place labels and exact coordinates. Open it in a new tab:
    the trip should plan once, and the trip parameters should disappear from the
    address bar. Refresh to confirm the saved trip returns without another plan
    request. Edit a stop, replan, then refresh and confirm the edited trip stays.
    If clipboard access is unavailable, **Copy this link** shows the link in a
    selected, read-only field.
15. Open **New trip**. Under Departure the form names the zone and its UTC
    offset, for example "US Central Time (CST, UTC−6)". Choose **US Pacific
    Time**: the typed clock time stays, is read as Pacific, and every time in
    the plan is shown in Pacific. The choice is kept across visits.
16. Click a heatmap glow away from the route line. The popup shows the glow's
    risk at the slider hour, the risk when the truck passes that point (the one
    that ranks routes), and that point's High-or-worse hours.
17. Select a route and open **When to avoid**. Each stretch forecast at High or
    worse in the next 48 h is listed with its road, miles and hours. "Your ETA
    falls inside" marks the ones this plan actually drives through.

For keyboard navigation, select a route and open its checkpoint list. Each
entry shows the arrival forecast, condition levels and risk drivers. Use
the arrow keys on a route’s risk strip and press Enter to inspect a segment.
Resizing the window preserves the map view. **Fit all routes** restores the full
trip. The forecast plays at 1× (1.8 s per trip hour), 2×, 4× or 8×. Missing readings appear as Unknown
and missing forecast cells are left off the heatmap.

The map and its `HeatmapLayer` live in React refs. The client transposes the
point-by-hour risk matrix once per plan. Slider movement schedules a canvas redraw
with the latest frame using `requestAnimationFrame`. Each known sample contributes
a colored radial gradient. Higher risk draws last and missing samples are skipped.
No API request, map rebuild or route redraw is needed to change forecast hours.

Check the map legend against the checkpoint labels. Low is green, Moderate
is yellow, High is orange, Severe is red and No Travel is purple. Gray
indicates missing weather.

---

## 4. API reference

All responses use one envelope: `{"success": bool, "data": object|null, "error": {"code","message","details"}|null}`.

### `GET /api/health/`

Returns `{"success": true, "data": {"status": "ok", "version": "1.2.0", "commit": "2852b6c"}, "error": null}`.
The UI header shows the same values, e.g. `v1.2.0 · 2852b6c`, so every deploy is visible.

### `GET /api/rules/check/`

Runs the brief's rules on fixed cases through the same risk engine that ranks
live routes, and returns the expected result next to the actual one. No outside
service is called. Sections: `recommendation` (each of the four criteria
deciding one case, plus a route with No Travel miles that is never recommended),
`load` (both load rules at their strict limits) and `thresholds` (both sides of
every band edge for wind, rain and snow). `all_passed` is true when every case
matches. The planner's **Risk guide → Run rules check** shows this report.

### `GET /api/places/suggest/?q=<text>&limit=5`

Type-ahead suggestions for the origin and destination fields.

| Param | Rules |
|---|---|
| `q` | 3–100 characters after trimming |
| `limit` | 1–8 (default 5) |

Results are US-only. Duplicates are removed by location, and results are
ordered with name-prefix matches first, then cities before addresses. When a
user picks a suggestion, send `"lat,lon"` as `origin` or `destination` in the
plan request. The backend parses coordinates directly, at full precision, and
skips geocoding.

```json
{"success": true, "error": null,
 "data": {"query": "dallas tx",
          "suggestions": [{"label": "Dallas, Texas, United States", "name": "Dallas",
                           "city": "Dallas", "state": "Texas", "country": "United States",
                           "lat": 32.7762719, "lon": -96.7968559, "type": "city"}]}}
```

- `name`, `city`, `state`, `country` and `type` may be `null`. `lat` and `lon` are always numbers.
- No match returns `200` with `"suggestions": []`.
- Errors:
  - 400 `validation_error` (`error.details.q` or `error.details.limit`)
  - 429 `throttled`, with a `Retry-After` header; this limit is separate from route planning
  - 502 `upstream_unavailable`
  - 504 `upstream_timeout`

Public Nominatim forbids autocomplete, so suggestions come from
[Photon](https://photon.komoot.io), which also uses OpenStreetMap data. The
final geocoding of free text in `POST /api/routes/plan/` still uses Nominatim.

### `POST /api/routes/plan/`

| Field | Type | Rules |
|---|---|---|
| `origin` | string | Required, 1–200 chars; a place name or `"lat,lon"` |
| `destination` | string | Required, must differ from the origin. Names compare case-insensitively with spaces collapsed; `"lat,lon"` inputs compare by value rounded to 5 decimals (about 1 m), so `"40,-100"` and `"40.0, -100.000"` are the same place (HTTP 400, `non_field_errors`) |
| `departure_datetime` | ISO-8601 | From 1 h ago up to 7 days ahead; a value without a timezone is read as UTC |
| `load_weight_lb` | number | 0 – 80,000 |
| `sampling_interval_miles` | int | `10`, `25` or `50` (default `25`) |
| `rest_breaks` | bool | Add FMCSA Hours-of-Service stops to the ETAs (default `true`) |
| `rest_plan` | object or null | Optional 10-h rests the driver chooses on one route: `{"route_id": 0-2, "rest_miles": [1-4 miles from the origin]}`. Miles outside the route are ignored |

Response fields per route include `average_risk`: the distance-weighted mean
risk on the 0–4 scale, with Unknown miles excluded. It is `null` when no miles
have known weather. `advisory` names the criterion that decided the
recommendation and lists any routes that were not eligible.

**Timing.** `duration_seconds`/`duration_hours` and `arrival_eta` are the
door-to-door trip time at truck speed, including rest stops; `driving_hours`
excludes the stops and `osrm_duration_hours` is OSRM's raw car-profile
estimate. Ranking uses the trip time as its last tie-breaker.

**Driver-chosen rests.** With `rest_plan`, that route's driver takes a 10-h
rest on reaching each chosen mile. A chosen rest restarts the 8-h and 11-h
clocks like an automatic one; an automatic stop still comes first when a
limit is reached before the chosen mile. Every ETA after the rest moves, and
the weather is read again at the new ETAs. These stops have `planned: true`.
Route numbers come from the same search, so a re-plan of the same trip keeps
them.

**Wait or detour.** The recommendation is the safest route for the requested
departure, and time only breaks ties, so a short route blocked for a few
hours can lose to a much longer detour. `wait_option` flags that case without
changing the recommendation. For waits of 1–24 whole hours, every other route
is ranked again at the later departure; a candidate must be eligible and no
riskier than the recommended route (same comparison as `departure_options`),
and its arrival, wait included, must be at least 1 h earlier. The earliest
arrival wins. It carries `route_id`, `label`, `wait_hours`,
`departure_datetime`, `arrival_eta`, `saves_hours`, the risk summary and a
`message`, for example `Route A arrives about 10 h sooner than Route C if you
wait about 4 h before leaving, with no more weather risk.` Each route also has
`extra_hours_vs_fastest` and `is_long_detour` (more than 1.25× the fastest
trip time).

**Departure options.** For departures +3, +6, +12 and +24 h, every checkpoint
ETA shifts by that offset and all routes are classified and ranked again with
the same rules (the weather window already covers these hours, so there are no
extra upstream calls). The safest offset is chosen by: eligible first, then
fewest Severe miles, fewest High miles, lowest average risk, then the earliest
time. A later time is suggested only when it is strictly safer.

**NWS alerts.** Each route is checked at up to 30 evenly spaced checkpoints
with `api.weather.gov/alerts/active?point=lat,lon`; shared points are looked
up once and answers are cached for 10 minutes. Alerts are what is active now,
not a forecast at the ETA, and never change risk or ranking. `alerts_status`
is `ok`, `partial` (some points failed), `unavailable` (all failed; the plan
still succeeds) or `disabled`. Points outside NWS coverage return no alerts.

Example advisories:

- `Route A via I 55 is recommended: fewest Severe miles (0.0 mi vs 25.0 mi on Route B).`
- `Route B is recommended: ties on Severe and High miles; lowest average risk (0.10 vs 1.00 on Route A).`
- `Route A is recommended: it is the only eligible route. Not eligible: Route B (No Travel miles).`

**Checkpoint cap.** If any route needs more than `MAX_CHECKPOINTS_PER_ROUTE`
checkpoints, the plan fails before any weather call with HTTP 422. The sampling
interval is never changed silently.

```json
{"success": false, "data": null,
 "error": {"code": "too_many_checkpoints",
           "message": "This route needs 412 checkpoints at 10 mi; the limit is 300. Choose 25 mi or a shorter trip.",
           "details": {"sampling_interval_miles": ["This route needs 412 checkpoints at 10 mi; ..."],
                       "max_checkpoints": 300, "required_checkpoints": 412}}}
```

**Unknown location.** If geocoding finds nothing, the plan fails with HTTP 422
`location_not_found`. `details.query` holds the text that was searched, and
the field that failed (`origin` or `destination`) holds the message, so the UI
can highlight it like any field error. Origin is checked first, so when both
are unknown only `origin` is reported.

```json
{"success": false, "data": null,
 "error": {"code": "location_not_found",
           "message": "Could not find a location for 'Atlantis QQ'.",
           "details": {"query": "Atlantis QQ",
                       "destination": ["Could not find a location for 'Atlantis QQ'."]}}}
```

Errors: 400 `validation_error` · 404 `not_found` · 405 `method_not_allowed` ·
422 `location_not_found` / `no_route_found` / `insufficient_distinct_routes` · 429 `throttled` ·
502 `upstream_unavailable` · 504 `upstream_timeout`.

---

## 5. Risk rules

Levels from lowest to highest: **Low (0), Moderate (1), High (2), Severe (3), No Travel (4)**.

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | < 25 | 25–34 | 35–44 | 45–54 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | > 3.0 |

Boundaries: each band includes its lower bound. A value on a shared edge goes
to the higher band (rain 0.25 is High). The exceptions are the top edges
written as `> x`: rain 1.00 and snow 3.0 are still Severe.

**Load-weight override.** It applies to wind only and only ever raises the level:

- Wind ≥ 55 mph → No Travel, whatever the load.
- Wind 45–54 mph and load > 30,000 lb → No Travel.
- Wind 35–44 mph and load > 40,000 lb → Severe.

**Checkpoint overall risk** is the highest of wind (with the load rule
applied), rain and snow. A missing measurement is skipped. If all three are
missing, the risk is Unknown.

**Segment miles.** Each stretch between two consecutive checkpoints gets the
worse of its two endpoint levels, a deliberately conservative choice. If both
endpoints are unknown, the stretch counts as `Unknown`.

**Average risk.** This is the sum of (level × miles) divided by the known
miles, so Unknown miles are excluded from the denominator. It is `null` when
no miles are known.

**Eligibility.** A route can be recommended only if it has **zero No Travel
miles** and **at least one mile with known weather**.

**Route ranking.** Eligible routes are compared in this exact order. Each
criterion only breaks ties in the ones before it:

1. Fewest Severe miles.
2. Fewest High miles.
3. Lowest average risk.
4. Shortest travel time.

Moderate and Unknown miles are not separate tie-breakers. Ineligible routes
rank after all eligible ones: first routes with no known weather, then routes
with No Travel miles. Rank 1 is recommended only when it is eligible.

---

## 6. Assumptions and limitations

- **ETA:** built from OSRM's per-step durations, so city streets are slower
  than interstates. Any stretch faster than `TRUCK_MAX_SPEED_MPH` (65 mph) is
  slowed to it, because the public OSRM profile is for cars. With
  `rest_breaks` on, FMCSA stops are added: a 30-minute break after 8 hours of
  driving and a 10-hour rest after 11 hours (which also restarts the 8-hour
  clock). The driver may also choose where to take 10-h rests (`rest_plan`).
  The 14-hour on-duty window, the 60/70-hour weekly limits, traffic,
  fuel and loading time are not modeled. Weather uses the hourly forecast
  nearest each ETA (`forecast_offset_minutes` shows the gap, at most 30 min).
- **Road names:** consecutive OSRM steps are grouped by route number (`ref`,
  e.g. `I 70; US 40` → `I-70`) or street name; unnamed ramps are folded into
  the road before them. Route `summary` lists the two longest roads.
- **Weather fields:** risk uses the 10 m sustained `wind_speed_10m`, as the
  brief's wind thresholds describe. `gust_mph` (`wind_gusts_10m`) is
  supplementary: it is returned for each checkpoint so drivers of high-profile
  trucks can see it, but it never changes a risk level, the load override or
  the ranking. It is `null` when Open-Meteo has no gust value. Gusts are often
  far above sustained wind (for example 24 mph sustained with 48 mph gusts near
  Cheyenne, WY), which is why a corridor can read Low while gusts look high.
  Rain is `rain` + `showers`. Snow is `snowfall`. Open-Meteo reports each as a
  total for the preceding hour, which is already a per-hour rate.
- **Three distinct routes:** every successful plan has exactly three routes.
  The router's own alternatives are used first. If fewer than three are
  usable, the planner asks for the fastest route through up to ten via points,
  nearest first, within 25 s. Six are at the trip's midpoint, offset sideways by
  12%, 25% and 38% of the straight-line distance on both sides. Four are at one
  third and two thirds of the way, offset by 20% on both sides, to find
  corridors that split early or late. Routes are compared after resampling
  every 0.25 mi, so vertex density and direction do not matter; a point counts
  as shared when the other route passes within 0.5 mi (both carriageways of a
  divided highway are one corridor). Each pair must have at least 20% of each
  route's length unshared. Candidates are rejected when they take more than
  160% of the fastest route's time, start or end more than 1 mi from it, loop
  back over themselves, or need a via point that OSRM moved more than 15 mi.
  Triples are chosen by checking every combination, not greedily. Weather is
  fetched only after three routes are chosen. Otherwise the answer is 422
  `insufficient_distinct_routes` with `details.required_routes` (3) and
  `details.found_routes`. The search is bounded, so it cannot prove that no
  other road exists. Single-corridor trips such as Cheyenne to Rock Springs and
  Sacramento to Reno over Donner Pass fail this way; the storm replay test
  feeds its recorded I-80 route straight to the planner.
- **Truck restrictions:** the public OSRM server uses a car profile, so truck
  limits (height, weight, hazmat) are not modeled; only the speed cap above
  adjusts for trucks.
- **Public upstream services:** geocoding (Nominatim), autocomplete (Photon),
  routing (OSRM demo server) and weather (Open-Meteo) are free public servers
  with no service guarantee. When one is down or slow the API answers with
  502 `upstream_unavailable` or 504 `upstream_timeout` in the usual envelope;
  nothing crashes and nothing partial is returned. Retrying a little later
  usually works, and cached answers (geocoding 24 h, weather 30 min) keep
  repeated trips working through short outages. A production deployment would
  use a self-hosted OSRM with a truck profile and a paid geocoder.
- **Usage limits:** Nominatim's usage policy allows 1 request per second, and
  the public OSRM and Open-Meteo servers are rate-limited. Responses are cached
  in process memory (LocMemCache), or in Redis when `REDIS_URL` is set.
- **Throttling:** without `REDIS_URL` the limit applies per process, so with
  2 gunicorn workers a client can make up to twice the rate. Set `REDIS_URL`
  to share one counter across every worker and server.
- **Logging and privacy:** location text is never written to the server log.
  An unknown location is logged as `location_not_found` with a 12-character
  SHA-256 fingerprint (`query_sha256`) of the normalized text, and upstream
  connection failures log only the error type, because the error text can
  contain the request's query string. The API response still echoes the
  location back to the client that sent it. Neither gunicorn nor Caddy writes
  access logs in the provided deployment, so `?q=` autocomplete queries are
  not recorded either.
- **Request time:** checkpoints from every route share one weather window and
  are fetched in parallel, in batches of 50 points with up to 4 requests in
  flight. Los Angeles → New York at 10 mi (2 routes, about 560 checkpoints)
  takes about 6 s end to end.

---

## 7. Versions

The release number lives in `backend/VERSION`; bump it in the PR that goes to
`production` (MAJOR.MINOR.PATCH). Add the release's notes to
`frontend/src/changelog.js` too: the header's **What's new** list shows them
once the server runs that version, and a test keeps that list in step with
this table. The commit next to it changes on every
deploy, even without a bump.

| Version | Release PR | Highlights |
|---|---|---|
| 1.7.0 | #69, #70 | Wait-or-detour warning under the recommendation; long-detour badge; Schedule with drive-again times; driver-chosen 10-h rests; arrival time per departure option; "What's new" log in the header |
| 1.6.2 | #65 | US time zone in the trip form with its UTC offset; clickable heatmap (risk at the slider hour vs when the truck passes); "When to avoid" per route |
| 1.6.1 | #60, #63 | Share-link polish (label length limit, refocused copy field); sample heatmap matches the checkpoint the truck is passing |
| 1.6.0 | #52, #53, #55, #58, #59 | Rules check proves each brief rule; share-trip links; wider three-route search (15 of 18 test trips) |
| 1.5.0 | #49, #50, #51 | Require three distinct routes (422 when fewer exist); keep trips after refresh; slower truck playback with speeds up to 8× |
| 1.4.0 | #44-#47 | Route weather comparison, upcoming hazard alerts while following, and HTTPS app domain |
| 1.3.2 | #42 | Location fields offer recent places and popular truck hubs before typing |
| 1.3.1 | #39 | Shorter route panel: cards first, timing, roads and departure time folded to one line; a note when fewer than three routes exist |
| 1.3.0 | #37 | Follow-truck driver view; the forecast timeline grows with long trips (up to 120 h) |
| 1.2.2 | #35 | Opening loader; the first screen asks for a trip instead of showing sample data |
| 1.2.1 | #33 | Map legend explains the `30m` break and `10h` rest pills |
| 1.2.0 | #30, #31 | Truck ETA timeline (per-road speed, 65 mph cap, FMCSA rest stops), road list with map highlight, smooth truck, departure-time advice, NWS alerts, greyed driven road, version in the header |
| 1.1.0 | #28 | Docker setup, outage handling, wind gusts, real-road sample, app icon and truck marker |
| 1.0.0 | #21 and earlier | Route planner, risk engine, ranking, heatmap, autocomplete, deploy pipeline |

## 8. Git workflow

- Branch from the latest `development`: `git checkout development && git pull origin development && git checkout -b feat/<name>`.
- Never commit or push directly to `development` or `production`. Open a PR into `development`.
- Use Conventional Commits (`feat:`, `fix:`, `test:`, `docs:` …).

---

## 9. Deployment and CI/CD

**Live test server:** https://skyhaul.kevinsorensen523.my.id (HTTPS, Let's Encrypt certificate renewed by Caddy). The same app also answers at http://43.153.70.242:8000. The UI is at `/` and the API at `/api/`.

### Server layout

```
Internet ──► Caddy ─┬─ skyhaul.kevinsorensen523.my.id (:443, :80 redirects to HTTPS)
                    └─ :8000 (plain HTTP by IP)
                         ├─ /api/*  ──► gunicorn 127.0.0.1:8100 (Django, systemd: weather-routing)
                         └─ /*      ──► /srv/weather-routing/dist (Vite build, SPA fallback)
```

| File in `deploy/` | Installed as | Purpose |
|---|---|---|
| `weather-routing.service` | `/etc/systemd/system/weather-routing.service` | gunicorn with 2 workers and a 120 s timeout |
| `Caddyfile` | appended to `/etc/caddy/Caddyfile` | serves the UI and proxies `/api/` (120 s read timeout). `index.html` is sent with `Cache-Control: no-cache`, so a release shows up without a hard refresh; hashed `/assets/*` files are cached for a year. Deploys do not change it: after editing, update the server copy and run `sudo systemctl reload caddy` |
| `env.example` | `/etc/weather-routing/env` (`root:ubuntu`, mode 640) | `DJANGO_DEBUG=false`, a secret key generated on the server, `NUM_PROXIES=1` |
| `remote-deploy.sh` | `/usr/local/bin/weather-routing-deploy` | checks out a commit from `production`, builds, and rolls back on failure |
| `build.sh` | run from the repo checkout | pip install, `npm ci && npm run build`, atomic static swap, restart, health check |

### Workflows (`.github/workflows/`)

| Workflow | Trigger | What it does |
|---|---|---|
| `ci.yml` | PRs and pushes to `development` / `production` | Backend: pytest with coverage ≥ 80 %. Frontend: `npm ci`, `npm test`, `npm run build`. |
| `deploy.yml` | push to `production`, or a manual run | Runs CI. If CI passes, SSHes to the server and runs `deploy <sha>`, then smoke-tests `/` and `/api/health/`. |

**Release flow:**

```
feature branch ──PR──► development ──PR──► production ──(GitHub Actions)──► server
```

Every commit that reaches `production` is deployed automatically. If the
build or health check fails, the server rolls back to the previous commit.

### Deploy key and secrets

The workflow uses a dedicated SSH key, not a personal one. On the server, that
key is restricted in `~/.ssh/authorized_keys` with
`restrict,command="DEPLOY_BRANCH=production /usr/local/bin/weather-routing-deploy"`.
It can only run `deploy <40-char sha>` for a commit that is on
`origin/production`, and it cannot open a shell.

Repository secrets:

| Secret | Value |
|---|---|
| `DEPLOY_HOST` | server IP |
| `DEPLOY_USER` | `ubuntu` |
| `DEPLOY_SSH_KEY` | private key of the dedicated deploy key |
| `DEPLOY_KNOWN_HOSTS` | `ssh-keyscan` output for the server (pins the host key) |

### Manual operations (on the server)

```bash
sudo systemctl status weather-routing         # backend status
sudo journalctl -u weather-routing -f         # backend logs
sudo systemctl reload caddy                   # after editing /etc/caddy/Caddyfile
SSH_ORIGINAL_COMMAND="deploy $(git -C ~/weather-aware-truck-routing rev-parse origin/production)" \
  DEPLOY_BRANCH=production weather-routing-deploy   # redeploy the current production commit
```

### First-time setup on a new Ubuntu server

1. Install the system packages: `sudo apt install python3-venv rsync caddy nodejs`.
2. Clone the repo to `~/weather-aware-truck-routing`.
3. Create `/etc/weather-routing/env` from `deploy/env.example`. Generate the
   secret key with `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`.
4. Install the systemd unit, the Caddy block and the deploy command as listed in
   the table above. Then run `sudo systemctl daemon-reload` and
   `sudo systemctl enable weather-routing`.
5. Run `bash deploy/build.sh` from the repo root, then `sudo systemctl reload caddy`.
6. Add the deploy key's public key to `~/.ssh/authorized_keys` with the
   restriction shown above, and set the four repository secrets.
