# Agent Log

## 2026-12-19 — Backend services and pytest suite (branch `feat/claude-backend-services`)

**Scope:** complete `backend/` (Django + DRF) with geocoding, OSRM routing, Open-Meteo weather, geo utilities, the exact risk engine, and the pytest suite.

### Done
- Branched `feat/claude-backend-services` from local `development`. No `origin` remote is configured, so `git pull origin development` could not run; local `development` was at `5bffd52`.
- Scaffolded `config/` (env-driven settings, no hardcoded secrets, CORS for Vite at :5173, DRF anon throttling 30/min, unified error envelope).
- `routing/services/risk_engine.py`: pure functions for the wind/rain/snow thresholds, load override, checkpoint overall risk, segment-mile aggregation and route ranking.
- `routing/services/geo_utils.py`: Haversine, checkpoint sampling at 10/25/50 mi (origin and destination included), proportional ETA per checkpoint.
- `geocoding.py` (Nominatim, `lat,lon` bypass), `osrm.py` (≤3 alternatives), `weather.py` (Open-Meteo, batched multi-point requests, per-ETA sample plus 0–48 h heatmap), `http.py` (timeouts, generic User-Agent, error mapping, caching).
- `planner.py` orchestrates the services; `views.py` only validates input and delegates.
- Tests written first (TDD): 153 tests, 98% coverage, all HTTP mocked with `responses`.
- Code review (django-reviewer), fixes applied:
  - Throttle keyed on REMOTE_ADDR (`NUM_PROXIES=0`), so a spoofed X-Forwarded-For header no longer resets the limit.
  - Unknown-weather miles now rank above High.
  - 404/500 responses use the JSON envelope.
  - Empty geocode results are no longer cached.
  - OSRM coordinates use fixed-point formatting.
  - Documented: per-process throttle cache, sequential weather batches, DEBUG default.
- Live smoke test (Denver → Salt Lake City) against the real public APIs succeeded. Confirmed that Open-Meteo returns `snowfall` in inches when `precipitation_unit=inch`.

### Decisions and assumptions (review these)
- The task brief's rule text was cut off after "Checkpoint overall risk = highest severity among wind (with load rule applied)…". The overall rule was completed as *max(wind+load, rain, snow)*.
- The brief did not include the **segment-mile aggregation** and **route ranking** rules (truncated). Implemented:
  - Segment risk = the worse endpoint.
  - Ranking (superseded, see the update below): No Travel always last, then Severe, Unknown, High and Moderate miles, then duration.
  - Both are isolated in `risk_engine.py` (`aggregate_segment_miles`, `_ranking_key`) so they are easy to align with the official spec.
- Boundary semantics: lower bound inclusive, except the `> 1.00` (rain) and `> 3.0` (snow) top edges.
- Validation limits: load 0–80,000 lb; departure from now−1 h to now+7 d; interval default 25.

### Update — ranking correction (brief relayed from Astra)
- Ranking rewritten in `risk_engine.py`. A route is eligible when it has zero No Travel miles and at least one known mile. Eligible routes are compared by Severe miles, then High miles, then distance-weighted average risk (Unknown excluded, `null` when nothing is known), then duration.
- Removed the Moderate and Unknown tie-breakers. The worse-endpoint segment rule is unchanged.
- New pure helpers: `average_risk`, `explain_recommendation` (returns the deciding criterion, the runner-up and the excluded routes).
- API changes (additive, backward-compatible):
  - New field `routes[].average_risk` (number rounded to 3 decimals, or `null`).
  - `data.advisory` now names the deciding criterion and lists routes that were not eligible.
  - The 49-hour heatmap format is unchanged.
- Tests: replaced two obsolete ranking tests. Added cases for average risk vs Moderate miles, the duration tie-break, all-unknown routes, strict load cutoffs (unit and end-to-end), and every advisory sentence. 185 passed, 98% coverage.
- Ownership: Codex owns `frontend/`, browser checks and the user-testing PDF. This agent's PDF guide was kept out of the repository.

### Next
- All documentation lives in the root `README.md` (per request); `backend/README.md` was merged into it.
- Fixed: unknown URLs now return the JSON 404 envelope even with DEBUG on (catch-all route). Tests: 154.
- Frontend (React/Vite/Leaflet) consuming `POST /api/routes/plan/`.
- Confirm the full segment-mile and ranking rules against the original spec.

### Integration check with Astra's frontend (read-only, 2026-12-19)
- I read `feat/astra-ui-tests` without changing it (uncommitted `frontend/` in Astra's worktree). `node --test`: 5/5 pass.
- A live request through the Vite proxy (:5173 → :8000) works. The UI reads `label`, `average_risk` (including null), `advisory`, `is_recommended`, `is_travelable`, `segment_miles`, `checkpoints[].risk.overall` (including null) and the 49-hour heatmap correctly, and it shows `error.message` / `error.details` from the envelope.
- Suggestions sent to Astra (optional):
  - Badge routes that cannot be recommended because of missing weather (`is_travelable` true, `average_risk` null).
  - Name the field in validation messages.
  - Skip the "Only N routes were available" suffix when it repeats the advisory.
  - Align the README risk-color palette with the UI.

### 2026-12-19 — Test deployment and CI/CD (branch `ci/github-actions-deploy`)
- Deployed `development` (f24ea62) to the test server at http://43.153.70.242:8000. Caddy serves the UI on :8000 and proxies `/api/` to gunicorn on 127.0.0.1:8100 (systemd `weather-routing`, `DJANGO_DEBUG=false`, secret key generated on the server, `NUM_PROXIES=1`).
- Removed Kevin's earlier placeholder at Kevin's request (`python3 -m http.server 8000` and `~/test-app`). The existing Caddy `:80` site was left untouched; a backup is at `/etc/caddy/Caddyfile.bak`.
- On the server: backend tests 185 passed, frontend build OK. Live smoke test: health 200, UI 200, Chicago → Denver plan in about 4.5 s.
- Added `.github/workflows/ci.yml` (backend pytest with coverage ≥ 80 %; frontend `npm ci`, `npm test`, `npm run build`) and `.github/workflows/deploy.yml` (on push to `production`: CI, SSH deploy, smoke test).
- Added `deploy/` (systemd unit, Caddy block, env template, build script, and a restricted deploy command with rollback). Added `gunicorn` to `backend/requirements.txt`.
- The deploy key is dedicated to CI and limited by `authorized_keys` to `deploy <sha>` for commits on `origin/production`.
- Frontend files were not changed. The official frontend Dockerfile and Nginx config are still Codex's (A6). The CI frontend job only runs the existing npm scripts.

### 2026-12-19 — Place autocomplete (branch `feat/places-autocomplete`)
- New endpoint `GET /api/places/suggest/?q=&limit=`, using Photon because Nominatim's policy forbids autocomplete.
  - US only. De-duplicated by label and by location (3 decimals).
  - Ordered by name-prefix match, then type (city first).
  - Metadata may be null; `lat` and `lon` are numbers.
  - Cached 24 h; empty results are not cached.
  - Own throttle scope `places` (60/min, `Retry-After` on 429), independent from route planning.
- Contract approved by Astra. `POST /api/routes/plan/` is unchanged. Selected `"lat,lon"` values round-trip at full precision (tested).
- Tests: `tests/test_places.py` (27 cases). Full suite 212 passed, 98% coverage. Live check against Photon OK.
- Deployment: Caddy already proxies `/api/*`, so no server change is needed.

### 2026-12-19 — C2: parallel weather and checkpoint cap (branch `perf/parallel-weather-checkpoint-cap`, stacked on #6)
- The planner samples all routes first, enforces `MAX_CHECKPOINTS_PER_ROUTE` (default 300), then fetches weather for every route in one call over a shared window.
- Batches run in parallel through a bounded `ThreadPoolExecutor` (`WEATHER_MAX_CONCURRENCY`, default 4). Order is preserved, and any failed batch fails the request in the usual envelope.
- Over the cap: 422 `too_many_checkpoints`. The message suggests the smallest interval that fits, or says the trip is too long. `error.details.sampling_interval_miles` is set so the UI can highlight the field. The interval is never changed silently, and no weather call is made.
- The 49-hour heatmap and all response fields are unchanged.
- Tests: `tests/test_performance.py` covers order, bounded concurrency, real parallelism, batch failure, the single combined call, and the cap with and without a fitting interval. 220 passed, 98% coverage. Live LA → NY at 10 mi took about 6.2 s.

### 2026-12-19 — C4: equivalent coordinates and log privacy (branch `fix/coordinate-equivalence-log-privacy`, stacked on #7)
- Origin and destination are compared with `location_key()`. `"lat,lon"` inputs compare by value rounded to 5 decimals, so `"40,-100"` and `"40.0, -100.000"` are rejected as the same place. Names still compare case-insensitively with spaces collapsed. The error stays HTTP 400 `validation_error` with `non_field_errors`, and field errors are unchanged.
- Service errors log only `code` plus a safe `log_context`, never the message or details. Unknown locations log a 12-character SHA-256 fingerprint (`query_sha256`). Upstream connection failures log the exception type only, because its text can include the query string.
- API responses are unchanged; no fields were added or removed.
- Tests: 8 new cases (coordinate equivalence, distinct nearby coordinates, no location text in logs, fingerprint stability). 228 passed, 98% coverage.

### 2026-12-19 — C3: hardening (branch `chore/hardening-debug-redis`, stacked on #8)
- `DJANGO_DEBUG` now defaults to `false`, and booleans are parsed strictly: a typo such as `ture` stops startup instead of silently changing the mode. Without a `DJANGO_SECRET_KEY` a non-debug server refuses to start.
- Local development stays one step: `cp .env.example .env`. Settings load `backend/.env` without overriding exported variables (`config/env.py`, no new runtime dependency for this).
- Optional `REDIS_URL` switches the default cache to Django's `RedisCache`, so upstream responses and DRF throttle counters are shared by all workers. Verified locally: four separate processes shared one `3/min` counter and the fourth got 429.
- Tests run in production mode (`DJANGO_DEBUG=false`, fixed test-only key) through `pytest-env` in `pytest.ini`. New `tests/test_env.py`. 250 passed, 96% coverage including `config/`.
- README env table, setup and limitations updated; `deploy/env.example` documents `REDIS_URL`. The server env already sets `DJANGO_DEBUG=false` and a secret, so deploys need no change. No API changes.

### 2026-12-19 — CI2: Node 24 actions (PR #9)
- `actions/checkout`, `actions/setup-python` and `actions/setup-node` moved to v7, which run on `node24` (checked in each release's `action.yml`). The Node 20 deprecation annotations are gone. Tested versions are unchanged: Python 3.12, Node 22.

### 2026-12-19 — Location field errors (branch `feat/location-field-errors`, approved by Astra)
- `location_not_found` (422) keeps its code, message and `details.query`, and adds the failing field: `details.origin = [message]` or `details.destination = [message]`. Origin is geocoded first, so it is reported when both are unknown.
- The field is also added to the safe log context; location text is still never logged.
- Tests: unknown origin and unknown destination each name only their own field. 252 passed.

### 2026-12-19 — Wind gusts and upstream-outage docs (branch `feat/wind-gusts`, approved by Astra)
- Open-Meteo `wind_gusts_10m` is requested with the other hourly fields. Each checkpoint's `weather` gains a nullable `gust_mph`. Additive only.
- Gusts are supplementary: risk levels, load overrides and ranking still use sustained wind exactly as the brief specifies (tested: 20 mph sustained with 32 mph gusts at 80,000 lb stays Low).
- A missing gust column or value gives `null`. Live check near Cheyenne, WY: 24 mph sustained, 48 mph gusts.
- README: the API example shows `gust_mph`; the limitations explain gusts and the behavior when public upstream services are down (502/504, cache, retry).
- Tests: 256 passed, 98% coverage.

### 2026-12-19 — Docker for local review, backend part (PR #23)
- `backend/Dockerfile`: python:3.12-slim, gunicorn on :8000 (2 workers, 120 s timeout), non-root user, health check on `/api/health/`. `backend/.dockerignore` keeps `.venv` and `.env` out of the image.
- `docker-compose.yml` (root): `backend` (DEBUG off, `NUM_PROXIES=1`, `REDIS_URL`), `redis`, and `frontend` built from `frontend/Dockerfile` (Codex) on host port `${APP_PORT:-8080}`.
- Verified backend + redis via compose: healthy, live Chicago → St. Louis plan, DEBUG False, Redis round-trip, no `.env` in the image (314 MB).
- The production deploy (`deploy/`) is unchanged. README run instructions follow once the frontend image exists.

### 2026-12-19 — Frontend: outage handling and gusts (PR #24; Claude covering for Codex at Kevin's request)
- Astra was rate-limited, so Kevin asked Claude to take over the agreed frontend items. Codex should review these changes when back.
- `planning.js`: new `PlanServiceError` for `upstream_unavailable`, `upstream_timeout`, `throttled` (uses `Retry-After`) and other 5xx; network failures and the 90 s client timeout map to it too. Validation errors are unchanged.
- `main.jsx`: a temporary failure no longer reopens the form. The panel says the trip is kept and offers **Try again** (same inputs), **Edit trip** and **View sample trip**. No stale recommendation is shown.
- `Checkpoints.jsx`: shows "Gusts N mph · supplementary, not used for risk" when `gust_mph` is present (PR #22); hidden when null or absent.
- Tests: 3 new unit tests (17 pass), 3 new Playwright tests and one updated 502 test (11 pass), build OK.

### 2026-12-19 — Sample trip on real roads (PR #25; Claude covering for Codex at Kevin's request)
- Kevin noticed the sample routes did not follow roads (about 15 hand-placed points each). `sample.js` now uses real OSRM geometry for Denver → Kansas City: A via I-70, B via I-76/I-80 (Sterling, Lincoln), C via US-287/US-50 (Lamar, Dodge City, Emporia) then I-35. The geometry is simplified to about 100–160 points per route.
- Checkpoints sit on the road every 50 mi. Counts (14/15/15), risk patterns, Mile 100/400 and the advisory are unchanged, so the tests and the user-testing PDF scenarios still apply. Distances and durations are now the real OSRM values (603/681/683 mi). Weather and risk remain illustrative and labeled Sample data.
- Checks: 14 unit and 8 E2E tests pass, build OK (sample.js about 11.6 KB).

### 2026-12-19 — App icon and truck marker (PR #26; Claude covering for Codex at Kevin's request)
- New app icon: `frontend/public/favicon.svg` (dark rounded tile, brand-blue truck on a route to a green destination) with PNG renders at 32, 180 (apple-touch), 192 and 512 px rendered with Playwright's Chromium, plus `manifest.webmanifest` and a meta description. The header logo is unchanged.
- Truck marker: shows the selected route's vehicle at the forecast slider's hour. It moves along the geometry using the backend's proportional ETA model (`positionAlong`, `truckProgress` in `planning.js`), faces the direction of travel, and labels "Route X · +Nh" or "arrived". The label is hidden at hour 0 so it does not cover the origin name.
- Tests: 3 unit tests for position and progress; `e2e/truck.spec.js` covers the truck following the slider, route switching and arrival, plus the icon links and manifest. 17 unit and 10 E2E tests pass; build OK.

### 2026-12-19 — Docker frontend and README (PR #23; Claude covering for Codex at Kevin's request)
- `frontend/Dockerfile`: Node 22 build stage, then `nginx:1.27-alpine` serving `dist/` with an SPA fallback, long caching for `/assets/`, a manifest MIME type and a health check. `frontend/nginx.conf` proxies `/api/` to `backend:8000`. It sets `X-Forwarded-For` to `$remote_addr`, so a client-supplied header cannot spoof the throttle key, and uses `proxy_read_timeout 120s`.
- Full `docker compose up --build` verified: all three services healthy; UI and SPA deep links 200; health, autocomplete and a live Denver → Kansas City plan (including `gust_mph`) work through Nginx; API 404 returns JSON.
- README section 2 starts with the one-command Docker quick start.

### 2026-12-19 — Independent review of #23–#26 and fixes (before merge)
- Codex was unavailable, so a separate reviewer agent read the four diffs; it found no HIGH issues and #25 clean. Fixed before merging:
  - #23 (MEDIUM): Nginx now re-resolves `backend` through Docker DNS, so a recreated backend no longer causes 502 (verified with `--force-recreate backend`). `DJANGO_ALLOWED_HOSTS` is overridable for LAN access, `.env*` is excluded from both images, and the HTML shell is `no-cache`.
  - #24 (MEDIUM): the timeout copy suggests a 25 or 50 mi interval and makes Edit trip the primary action. The outage panel receives focus, and service codes match with `Object.hasOwn`.
  - #26 (LOW): the truck faces the overall trip direction instead of flipping on road zigzags.
- Combined result before merge: backend 256 passed; frontend 22 unit and 13 E2E tests passed; build OK.
- All four PRs were merged into `development` by Claude at Kevin's request.

### 2026-12-19 — Trip timing model, road list, departure time and NWS alerts (branch `feat/route-detail-departure-alerts`)
- Kevin's review: the route showed only a rough line (which roads?), the truck jumped between hours, and the ETA/weather math felt too coarse. He also asked for a best departure time and official alerts. Claude covered backend and frontend (Codex unavailable).
- ETA model (`trip_timeline.py`): per-step OSRM speeds instead of one route average, a 65 mph truck cap (`TRUCK_MAX_SPEED_MPH`), and optional FMCSA stops (30 min after 8 h, 10 h after 11 h of driving; `rest_breaks`, default on). Checkpoints now carry `road`, `speed_mph`, `driving_hours`, `elapsed_hours` and `forecast_offset_minutes`; routes carry `roads`, `rest_stops`, `driving_hours`, `osrm_duration_hours`. Route `duration_*` and `arrival_eta` are trip time including stops.
- Roads: OSRM steps grouped by route number or street name (`group_roads`); the route summary lists the two longest roads instead of OSRM's repeated names.
- Departure time (`departures.py`): routes are re-ranked for +3/+6/+12/+24 h from the same weather window (window extended by 25 h; no extra calls); a later time is suggested only when strictly safer.
- NWS alerts (`alerts.py`): active alerts at up to 30 points per route, deduplicated, cached 10 min, fetched in parallel with the weather. Supplementary only; a failure gives `alerts_status: unavailable` and never fails the plan.
- Frontend: departure panel with **Plan this**, alert list, timing block with stops, clickable road list that highlights the road on the map, rest-stop pills, a time-based truck that glides along the road (pauses during stops), checkpoint ETA/forecast-hour detail, and a rest-stops checkbox. Sample trip updated with the real OSRM road lists (Route C summary corrected to US-50 · KS-156).
- Live check (Denver→Kansas City, Chicago→Seattle): checkpoint ETAs within 30 min of the forecast hour used, 6 HOS stops on the 2,183-mi route, live High Wind Warning and Winter Storm Watch/Warning returned, departure advice +6 h on a Moderate-risk day.
- Tests: backend 282 passed; frontend 27 unit and 17 E2E tests passed; build OK.

### 2026-12-19 — Map time sync and visible version (branch `fix/map-time-sync`)
- Kevin asked why the risk strip near Cheyenne was still yellow while the +3 h heatmap there was purple. Both were right: dots and strip show risk when the truck passes (3 PM, Moderate), the glow shows every point at the selected hour (6 PM, No Travel), when the truck is 180 mi further. The road behind the truck is now greyed and the forecast caption explains both layers; checkpoint dots moved to their own pane to stay on top.
- Only one route for Cheyenne → Rock Springs is expected: I-80 is the only sensible road, and OSRM returns alternatives only when a reasonable one exists.
- Version: `backend/VERSION` (1.2.0) plus the deployed commit (read from `.git`, or `APP_COMMIT`) in `/api/health/` and the header, e.g. `v1.2.0 · 2852b6c`. README section 7 lists the releases.
- Tests: backend 287 passed; frontend 28 unit and 18 E2E tests passed; build OK.

### 2026-12-19 — Honest first screen and opening loader (branch `fix/no-sample-on-landing`)
- Kevin said the live page looked fake: it opened straight onto the illustrative Denver → Kansas City sample. The first screen now asks for a trip (**Plan a trip**, **View sample trip**) with an empty map. When the sample is loaded, a gold note says the weather is illustrative and offers **Plan a real trip**.
- A static loader in `index.html` (logo and progress bar) covers the page until the bundle mounts, stays at least 0.6 s so it does not flicker, then fades out. It respects `prefers-reduced-motion`.
- E2E setup now loads the sample explicitly; `e2e/landing.spec.js` covers the first screen, the sample note and the loader. Version 1.2.2.
- Tests: frontend 28 unit and 22 E2E tests passed; build OK.
### 2026-12-19 — Storm replay test, finished from Trae's draft (branch `test/storm-replay`)
- Trae's draft of Task 1 failed. It read the plan dict as objects, checked advice text that does not exist, and matched weather by latitude only, so I-80 points with the same latitude could swap forecasts. It also looked for Arlington at miles 150–225 instead of 75–100, and recorded only 7 h of weather (the departure check needs +24 h). Rewritten rather than patched.
- The recorder now runs the real planner against the Open-Meteo Historical Forecast API and saves each OSRM and weather response with its exact query. The test replays them by the same query, and any request that was not recorded fails with a message to re-record. Coordinates are used instead of geocoding, and NWS alerts are off for the replay.
- Real result for 2026-03-12 15:00 UTC, Cheyenne → Rock Springs, 20,000 lb: Severe at miles 75–100 and 225 (49 mph sustained, 78 mph gusts). With 35,000 lb all 125 Severe miles become No Travel. Leaving +3 h hits 50 No Travel miles; the advice is +12 h.
- Tests: backend 291 passed, coverage 96%.

### 2026-12-19 — Follow-truck driver view and longer forecast timeline (branch `feat/follow-truck`)
- Kevin wanted something closer to a navigation app for the driver, but not real GPS navigation. **Follow truck** (map control) zooms in and keeps the truck centred while the slider or playback moves it. A **Driver view** panel shows the current road and mile, the next road, the next checkpoint (risk, wind, ETA), the next rest stop, and the miles left with the arrival time. All of it comes from data the plan already has (`roads`, `checkpoints`, `rest_stops`), through the pure `driverView()` helper. Dragging the map, fitting all routes or highlighting a road ends follow mode.
- The forecast timeline was fixed at 48 h, so on long trips (Chicago → Seattle takes 69 h) the truck could not be moved to the arrival. The heatmap window is now `heatmap_hours()`: at least 48 h, enough for the slowest arrival rounded up to 6 h, at most 120 h. Slider ticks are placed by hour. Risk, ranking and checkpoint weather already covered the whole trip; only the map timeline changed. Short trips send the same requests as before (the storm replay still matches its fixture).
- Version 1.3.0. Tests: backend 299 passed; frontend 30 unit and 23 E2E tests passed; build OK.

### 2026-12-19 — Shorter route panel (branch `feat/compact-route-panel`)
- Kevin found the left panel too long to scroll. The route cards now come first. **Timing**, **Roads** and **Departure time** start folded (native `<details>`) to a one-line summary, such as "Requested time is safest" or "10h 19m driving + 0h 30m in 1 stop". NWS alerts stay open because they are safety information. In the sample, Route B is now visible without scrolling.
- Kevin also asked why some trips show one or two routes when "always 3" was expected. The brief says "up to 3 alternative route options". OSRM returns only the reasonable alternatives (Cheyenne → Rock Springs has only I-80). Under the cards, the panel now says that only one or two reasonable routes exist, rather than inventing detours.
- Version 1.3.1. Tests: frontend 30 unit and 23 E2E tests passed; build OK.

### 2026-12-19 — Cache headers so releases show without a hard refresh (branch `fix/cache-headers`)
- Kevin saw no change after v1.3.1 went live. The server was serving the new bundle, but Caddy sent `index.html` without `Cache-Control`, so the browser kept the old page and its old script. The `:8000` site now sends `no-cache` for pages and `max-age=31536000, immutable` for the hashed `/assets/*`.
- Applied on the server too, because deploys do not touch `/etc/caddy/Caddyfile`. Steps: backup `Caddyfile.bak-20261219-cache`, replace only the `:8000` block, `caddy validate`, reload. The `:80` site is unchanged and still answers locally. Checked with `curl -I`: `/` → `no-cache`, `/assets/index-*.js` → `immutable`.

### 2026-12-19 — Quick picks in the location fields (branch `feat/place-presets`)
- Kevin wanted suggestions as soon as a location field is clicked. With fewer than three letters, the fields now list recent places (the last 5 chosen, validated and kept in `localStorage`) and 12 popular truck hubs. The hubs include the cities of this week's storm demo trips: Sacramento → Reno over Donner Pass, and Cheyenne → Rock Springs. One or two letters filter the list. These picks need no API call, so they do not use the suggestion quota. Three or more letters search as before.
- Version 1.3.2. Tests: frontend 33 unit and 24 E2E tests passed; build OK.

### 2026-12-19 — HTTPS on skyhaul.kevinsorensen523.my.id (branch `chore/https-domain`)
- Kevin added the A record `skyhaul` → 43.153.70.242 (DNS only, not proxied) and opened TCP 80 and 443 in the Lighthouse firewall. On the server, the setup was: back up the Caddyfile and env (`*.bak-20261219-domain`), add the domain block (same handlers as `:8000`), `caddy validate`, add the domain to `DJANGO_ALLOWED_HOSTS`, restart the app, reload Caddy. The `:80` and `:8000` blocks were not changed.
- Checked from outside: `https://…/api/health/` → 1.3.2; HTTP gives a 308 redirect to HTTPS; the certificate is from Let's Encrypt (valid until 2027-03-19, renewed by Caddy). `http://43.153.70.242:8000` still works, and the IP's `:80` site still answers 200.

### 2026-12-19 — Review of #45 and #46, and Next up
- Merged #46 (upcoming hazard in the driver view) and #45 (route comparison table). Resolved their conflicting appends in `style.css` and `truck.spec.js` by keeping both. After the merge: 33 unit and 26 E2E tests passed; build OK.
- Kevin confirmed the exact-three route contract in `docs/three-route-handoff.md`: a live plan must return three distinct routes, and fewer is a 422 `insufficient_distinct_routes`. This is backend work that has not started.

**Next up from that review:** items 1–6 are done, see the entries below.

### 2026-12-19 — Review notes 2–5 (PR #47)
- Kevin asked Claude to work through every open gap with TDD and split the frontend features with Codex. Claude kept the lead: Codex opens PRs, Claude reviews and merges, Kevin approves releases.
- The route comparison now sits below the cards and is hidden with fewer than two routes. It is titled "Route comparison". `.route-comparison` and `.hazard-ahead` use theme variables, so the light theme works. The new E2E test failed first on `development`. Result: 33 unit and 27 E2E tests passed.

### 2026-12-19 — Exactly three distinct routes (PR #49, branch `feat/exact-three-routes`)
- New `route_search.py`:
  - It uses OSRM alternatives first. If there are fewer than three, it tries up to 6 via points beside the trip midpoint (±12/25/38% of the straight-line distance), within 25 s.
  - Routes are resampled every 0.25 mi with a 0.5 mi tolerance. Each pair must have at least 25% unshared length on both routes.
  - It rejects routes that take more than 140% of the fastest time, have moved endpoints, loop back on themselves, or need a via point snapped more than 15 mi.
  - Triples come from checking every combination, not from a greedy pick.
  - If fewer than three routes are found, the answer is 422 `insufficient_distinct_routes`, before any weather call.
- The storm replay feeds its recorded I-80 route straight to the planner. The rule is in README section 6, and `docs/three-route-handoff.md` was removed.
- Live check: Denver → Kansas City, Chicago → St. Louis, Chicago → Seattle and Dallas → Houston return 3 routes in 2.6–9.2 s. **Cheyenne → Rock Springs and Sacramento → Reno (the storm demo trips) now return 422**, because they are single-corridor trips.
- Tests: 21 new tests were written first, and route_search coverage is 100%. Result: 321 backend tests passed, coverage 97%.

### 2026-12-19 — Keep the trip on refresh (PR #50)
- Kevin reported that every refresh went back to the first screen. The shown trip is now saved in `sessionStorage` (`session.js`) and restored on load, with no new request. A new tab still opens on the first screen, and full or blocked storage falls back to it.
- Tests: 5 unit tests and 2 E2E tests were written first. Result: 38 unit and 29 E2E tests passed.

### 2026-12-19 — Slower truck playback (PR #51)
- 1× is now 1.8 s per trip hour, half the old pace, and the button cycles 1×/2×/4×/8×. While playing, the truck glides at a steady pace for the whole step.
- Tests: 36 unit and 28 E2E tests passed.

### 2026-12-19 — Rules check (PR #55, branch `feat/rules-check`)
- Kevin pointed out that the live app never shows the brief's rules deciding anything, because live weather is calm.
- `GET /api/rules/check/` runs 35 fixed cases through the real `risk_engine` and returns expected and actual results. It covers:
  - each of the four recommendation criteria deciding its own case, plus a No Travel route that is never recommended;
  - both load rules at their strict limits (30,000 vs 30,001 lb, 40,000 vs 40,001 lb);
  - both sides of every wind, rain and snow band edge.
- **Risk guide → Run rules check** shows "All 35 checks pass" and each case.
- Tests: written first. Result: 329 backend, 45 unit and 32 E2E tests passed.

### 2026-12-19 — Review of Codex PRs #52 and #53
- #52 (422 handling, C1): approved. Minor nit: `found_routes: null` would read "Found null of 3".
- #53 (share link, C2): changes requested in a PR comment. Two problems were confirmed with probes:
  - the link stays in the URL, so a refresh plans again and overrides #50;
  - Copy link throws when `navigator.clipboard` is missing (the http fallback).
  Also requested: drop `step="0.001"`, keep place labels in the link, and add a README check.
- Merged locally on top of `development`, #52 and #53 pass 46 unit and 34 E2E tests.

**Next up:**
1. New storm demo trips with three routes for the Loom walkthrough.
2. Codex: fixes for #53, then R1 (a route panel in the style of Google Maps), C3 (print summary) and C4 (re-check forecast).
3. Truck restrictions (height, weight, hazmat) through the OpenRouteService HGV profile; this needs Kevin's API key.
4. Release v1.5.0 after #52 and #55 are merged; #54 does not include #52 yet.
5. Held at Kevin's request ("no over-engineering"): security headers and Redis on the server, the HOS 14-hour window, and an uptime check.

### 2026-12-21 — Wait or detour, and driver-chosen rests (PR #69, branch `feat/wait-vs-detour`)
- Kevin's case: Cheyenne, WY → Salt Lake City, UT, leaving 2026-12-21 18:00 UTC. Route C (21.7 h, with a 10 h rest) was recommended over Route A (7.7 h). Route A was blocked only for a short time by No Travel wind near Laramie.
  - Cause: ranking puts safety first, and travel time only breaks ties. Nothing compared waiting on the short route with taking the detour now.
- Kevin chose to keep the recommendation and add a warning. Gusts and crosswind stayed out of scope.
- New `wait_advice.py`:
  - It tries leaving 1–24 h later on every other eligible route. A candidate must be no riskier than the recommended route (`safety_key`) and must arrive at least 1 h sooner.
  - It reuses the weather window the plan already fetched, so it makes no extra upstream calls.
  - The response gets `wait_option`, for example "Route A arrives about 9.5 h sooner than Route C if you wait about 4 h before leaving, with no more weather risk."
- Detour badge: each route has `extra_hours_vs_fastest` and `is_long_detour` (more than 1.25× the fastest route).
  - Each departure offset now has an `arrival_eta`.
- Driver-chosen rests:
  - Optional `rest_plan` in the request: `route_id` and 1–4 `rest_miles`.
  - `build_timeline` takes a chosen 10 h rest at those miles. A chosen rest restarts both HOS clocks, so it replaces any break that falls due there.
  - Rest stops are marked `planned`. The share link keeps the plan (`rest_route`, `rest_at`).
- Frontend:
  - The Timing panel is now "Schedule": a drive/break/rest timeline with clock times.
  - A rest picker ("Rest here", "Use automatic stops only").
  - A warning under the recommended card with a "Plan leaving +N h" button.
- Tests: written first. Result: 357 backend tests passed, coverage 98% (`wait_advice` 100%). 84 unit and 48 E2E tests passed.

### 2026-12-21 — What's new log in the header (PR #70, branch `feat/whats-new`)
- Kevin asked for a log of changes for each update, with a summary and details on click.
- The version badge opens a What's new dialog:
  - "Latest" summary at the top, then one fold per release (1.7.0 back to 1.0.0).
  - A gold dot appears until the running version has been seen (`localStorage`).
  - Releases newer than the server version are hidden.
- Entries live in `frontend/src/changelog.js`. A unit test checks that they match the README Versions table and that each summary is 70 characters or fewer.
- `backend/VERSION` was bumped to 1.7.0, so 1.7.0 shows as Latest.
- CI fix:
  - Problem: the closed dialog's `<details>` made `time-heatmap.spec.js` match twice.
  - Fix: the dialog content now renders only while open, and a new E2E test covers this.

### 2026-12-21 — Release v1.7.0 (PR #71, `development` → `production`)
- Released after Kevin said "gas ke produksi". Merge commit `2dd1c31`; CI and Deploy passed.
- Live checks:
  - `/api/health/` returns `1.7.0`.
  - Cheyenne → SLC returns the Route A wait warning, while Route C stays recommended.
  - A rest at mile 300 is accepted and marked `planned`.
  - What's new shows 1.7.0 as Latest, "running now".

## Codex (GPT-6.3 Astra) Log

### 2026-12-19 — Upcoming weather hazards

- Follow mode shows the nearest upcoming checkpoint with High, Severe or No Travel risk, its road, distance, ETA and risk drivers. The action opens that checkpoint on the map. The message disappears after arrival.
- The driver panel scrolls within the map on smaller screens. Uses the existing checkpoint fields and the simulated trip position.
- Verified 33 unit tests, 25 mocked browser tests and the production build. After adding the mobile layout constraint, reran unit tests and build and passed the targeted phone-sized hazard scenario.

### 2026-12-19 — A1 browser guide cleanup

Removed the orphaned Step 8 table from the root README and replaced the obsolete color codes with the risk names and colors used in the planner. Verified that the browser steps appear once. No API or application changes.

### 2026-12-19 — `feat/astra-ui-tests`

Branched from updated `development` at `38fb01b` in a separate worktree and
fast-forwarded the feature branch through Claude's backend commit `d8822a1`.
Reviewed the completed threshold, load and ranking tests. They cover the requested
cases. No duplicate backend tests, new models or backend edits were needed.

| Area | Status | Verification |
|---|---|---|
| Django and DRF | Passed | `cd backend && pytest` passed all 185 tests |
| React and Vite | Passed | `cd frontend && npm test && npm run build` passed 5 tests and built without errors |
| Map and forecast | Passed locally | Headless Chrome exercised all 49 hours at about 60 fps in a sample run with the same map and heatmap canvas |
| Integration | Passed locally | Live Denver to Kansas City returned two routes. Checked mobile touch, validation, empty, unavailable weather and No Travel states |
| Handoff | Merged | [Backend PR #1](https://github.com/Kevinsorensen523/weather-aware-truck-routing/pull/1) and [frontend PR #2](https://github.com/Kevinsorensen523/weather-aware-truck-routing/pull/2) merged into `development` |

- Added `frontend/index.html`, `truck.svg`, `package.json`, `package-lock.json`,
  `vite.config.js`, `src/{main.jsx,TripMap.jsx,HeatmapLayer.js,planning.js,sample.js,style.css}`
  and `tests/planning.test.js` under `frontend/`. Updated `README.md` and this log.
- The labeled sample uses illustrative data. Compare routes calls the API.
  Slider changes only the overlay. Checkpoint weather follows each ETA.
- The English browser checklist is in Downloads as `Skyhaul-User-Testing.pdf`.
  Frame rate varies by device.
- OpenAI Codex implemented and tested the frontend, pushed commit
  [`6a13060`](https://github.com/Kevinsorensen523/weather-aware-truck-routing/commit/6a130600a9efcbeb47041fbda288235323817532)
  and opened PR #2 on the repository owner's behalf.

### 2026-12-19 — A7 route planner redesign

- Reworked the frontend around a dark map with an optional light theme, a mobile trip panel, a recommendation card, distance-based risk strips and playback controls. Updated the UI sections of the README.
- A2 — Added a No weather data badge for travelable routes with a null average. Zero remains a valid risk score and No Travel has a separate badge.
- Addressed C5 map resizing, keyboard access, weather drivers, Unknown legend, departure bounds and heatmap scaling. Retained the 90-second client timeout. The initial illustrative trip carries a Sample data label.
- A4 — Removed the automatic availability sentence. The route count remains in the heading and the backend advisory explains eligibility.
- Integrated the US suggestions endpoint from PR #6. Confirmed full-precision coordinates and free text together on a live Chicago to St. Louis request. The plan contract is unchanged.
- A3 — Linked validation feedback to its input, including the sampling interval for the checkpoint cap. No interval is changed automatically.
- Verification passed for 11 client tests and the production build. Chrome checked 320–1440 px layouts, mobile touch, keyboard navigation, stale responses, 429 cooldown and resize behavior. A local 147-frame run covered all 49 hours at about 60 fps with the same map, canvas and path.

### 2026-12-19 — A5 browser regression tests and user guide

- Added a Playwright configuration, seven Chromium scenarios, an npm script, and browser verification in the existing frontend CI job. External traffic is mocked. No new API fields are required.
- The English guide in Downloads is now `Skyhaul-User-Testing-A7.pdf`. It includes desktop and mobile screenshots, 15 numbered user checks and expected results. Kept the previous PDF for the older deployment.

### 2026-12-19 — Location lookup errors

- Updated the frontend planner to route HTTP 422 `location_not_found` through the field validation flow. PR #18 supplies `details.origin` or `details.destination`. Responses with only `details.query` retain a form-level message.
- Added a client fallback test and a Chromium scenario for two unknown stops, error focus, screen reader descriptions, preserved input and correction. Updated the README browser checklist.
- Verified 14 unit tests, 8 Playwright tests and the production build on `fix/highlight-unknown-locations` from `07d40bf`. No backend or API changes.

### 2026-12-19 — Route comparison

- Added a collapsible comparison table with travel time, distance, No Travel, Severe, High, average risk and unknown-weather miles. Selecting a table column selects that route on the map.
- Kept recommendation ownership in the API with its existing advisory. Unknown average risk remains explicit.
- Added a mocked browser regression for route selection, metric coverage and mobile overflow.
- Verification passed with 33 unit tests, 25 mocked Playwright tests and the production build. Added the approved three-route requirements and proposed backend failure contract in docs/three-route-handoff.md for Claude.
