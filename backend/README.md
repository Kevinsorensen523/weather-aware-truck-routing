# Weather-Aware Truck Routing — Backend

Django REST Framework API that returns up to three route options between two
locations, scores each one for weather risk at the truck's ETA along the route,
and ranks them safest-first. It is stateless: no database and no authentication.

## Quick start

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate   # or: uv venv .venv
pip install -r requirements.txt
python manage.py runserver 8000
```

Run the tests (every external HTTP call is mocked):

```bash
pytest -q                                   # 153 tests
pytest --cov=routing --cov-report=term-missing
```

Configuration comes from environment variables. All are optional in development
(see [.env.example](.env.example)). `DJANGO_SECRET_KEY` is required when
`DJANGO_DEBUG=false`.

## Layout

```
backend/
├── config/              settings.py, urls.py, wsgi.py
├── routing/
│   ├── serializers.py   request validation
│   ├── views.py         thin controllers (validate -> planner -> envelope)
│   ├── urls.py
│   ├── exceptions.py    domain errors + API-wide error envelope
│   └── services/
│       ├── geocoding.py   Nominatim lookup ("lat,lon" input bypasses it), 24 h cache
│       ├── osrm.py        up to 3 alternatives (geometry, distance, duration), 15 min cache
│       ├── weather.py     Open-Meteo hourly data, batched 50 points/request, 30 min cache
│       ├── geo_utils.py   Haversine, checkpoint sampling (10/25/50 mi), ETA per checkpoint
│       ├── risk_engine.py pure risk rules, segment-mile aggregation, ranking
│       ├── planner.py     orchestration used by the view
│       └── http.py        shared GET helper: timeout, User-Agent, error mapping, caching
└── tests/               test_risk_engine.py, test_geo_utils.py, test_api.py, test_services.py
```

## API

All responses use one envelope: `{"success": bool, "data": object|null, "error": object|null}`.

### `GET /api/health/`

`{"success": true, "data": {"status": "ok"}, "error": null}`

### `POST /api/routes/plan/`

| Field | Type | Rules |
|---|---|---|
| `origin` | string | required, 1–200 chars; place name or `"lat,lon"` |
| `destination` | string | required, must differ from origin |
| `departure_datetime` | ISO-8601 | from 1 h ago up to 7 days ahead; a value without a timezone is read as UTC |
| `load_weight_lb` | number | 0 – 80,000 |
| `sampling_interval_miles` | int | one of `10`, `25`, `50` (default `25`) |

Response `data` contains:

- `request`: echo of the inputs, with resolved coordinates.
- `recommended_route_id`: `null` when every route has No Travel miles.
- `advisory`: one human-readable sentence.
- `risk_levels`: the legend.
- `routes[]`: sorted by `rank`. Each route has `label`, `is_recommended`,
  `is_travelable`, `distance_miles`, `duration_hours`, `arrival_eta`,
  `max_risk_level`, `segment_miles` (miles per level plus `Unknown`),
  `geometry` (`[lat, lon]` pairs), `checkpoints[]` and `heatmap`.
- Each item in `checkpoints[]` has `mile`, `eta`, `weather` (wind mph,
  rain in/hr, snow in/hr, forecast hour) and `risk` (overall, per condition,
  and `drivers`).
- `heatmap` has `hour_offsets` (0–48), `hours`, up to 30 corridor `points`, and
  `risk[point][hour]` as level integers (0–4, or `null` when unknown).

Error codes:

| HTTP | `error.code` | When |
|---|---|---|
| 404 | `not_found` | unknown URL |
| 400 | `validation_error` | invalid input (`error.details` lists each field) |
| 405 | `method_not_allowed` | wrong HTTP method |
| 422 | `location_not_found` | the geocoder has no match |
| 422 | `no_route_found` | OSRM cannot connect the points |
| 429 | `throttled` | more than 30 requests/min per IP (`API_THROTTLE_RATE`) |
| 502 | `upstream_unavailable` | an external service is down or returned bad data |
| 504 | `upstream_timeout` | an external service timed out (`HTTP_TIMEOUT_SECONDS`, default 10) |

## Risk rules

Levels from lowest to highest: Low (0), Moderate (1), High (2), Severe (3), No Travel (4).

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | < 25 | 25–34 | 35–44 | 45–54 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | > 3.0 |

Boundaries: each band includes its lower bound. A value on a shared edge goes
to the higher band (rain 0.25 is High). The exceptions are the top edges
written as `> x`: rain 1.00 and snow 3.0 are still Severe.

Load-weight override (applies to wind only, and only ever raises the level):

- Wind ≥ 55 mph → No Travel, whatever the load.
- Wind 45–54 mph and load > 30,000 lb → No Travel.
- Wind 35–44 mph and load > 40,000 lb → Severe.

**Checkpoint overall risk** is the highest of wind (with the load rule
applied), rain and snow. A missing measurement is skipped. If all three are
missing, the risk is Unknown.

**Segment miles.** Each stretch between two consecutive checkpoints gets the
worse of its two endpoint levels, a deliberately conservative choice. If both
endpoints are unknown, the stretch counts as `Unknown`.

**Route ranking** sorts routes in this order, comparing each key only when the
earlier ones tie:

1. Routes with any No Travel miles always rank last.
2. Fewer No Travel miles.
3. Fewer Severe miles.
4. Fewer Unknown miles (missing weather could hide danger, so it ranks above High).
5. Fewer High miles.
6. Fewer Moderate miles.
7. Shorter duration.

Rank 1 is recommended only if it has zero No Travel miles.

## Assumptions and limitations

- **ETA:** each route's speed is treated as constant, so the ETA at a
  checkpoint is departure + duration × (mile ÷ route miles). Weather uses the
  forecast hour nearest that ETA.
- **Weather fields:** wind is the 10 m sustained `wind_speed_10m`, not gusts.
  Rain is `rain` + `showers`. Snow is `snowfall`. Open-Meteo reports each as
  a total for the preceding hour, which is already a per-hour rate.
- **Truck restrictions:** the public OSRM server uses a car profile, so truck
  limits (height, weight, hazmat) are not modeled.
- **Usage limits:** Nominatim's usage policy allows 1 request per second, and
  the public OSRM and Open-Meteo servers are rate-limited. Responses are cached
  in process memory (LocMemCache). Failed geocoding lookups are not cached.
- **Throttling:** the limit applies per process. Behind a reverse proxy, set
  `NUM_PROXIES`; with several workers, use a shared cache such as Redis.
- **Request time:** weather batches run one after another. A cross-country
  route at a 10-mile interval can take several seconds.
- **`DJANGO_DEBUG`:** defaults to `true` for local development. Set it to
  `false` and provide `DJANGO_SECRET_KEY` in production.
