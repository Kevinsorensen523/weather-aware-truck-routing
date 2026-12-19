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

### Integration check with Astra's frontend (read-only, 2026-12-19)
- I read `feat/astra-ui-tests` without changing it (uncommitted `frontend/` in Astra's worktree). `node --test`: 5/5 pass.
- A live request through the Vite proxy (:5173 → :8000) works. The UI reads `label`, `average_risk` (including null), `advisory`, `is_recommended`, `is_travelable`, `segment_miles`, `checkpoints[].risk.overall` (including null) and the 49-hour heatmap correctly, and it shows `error.message` / `error.details` from the envelope.
- Suggestions sent to Astra (optional):
  - Badge routes that cannot be recommended because of missing weather (`is_travelable` true, `average_risk` null).
  - Name the field in validation messages.
  - Skip the "Only N routes were available" suffix when it repeats the advisory.
  - Align the README risk-color palette with the UI.

### Next
- All documentation lives in the root `README.md` (per request); `backend/README.md` was merged into it.
- Fixed: unknown URLs now return the JSON 404 envelope even with DEBUG on (catch-all route). Tests: 154.
- Frontend (React/Vite/Leaflet) consuming `POST /api/routes/plan/`.
- Confirm the full segment-mile and ranking rules against the original spec.
