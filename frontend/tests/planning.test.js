import test from 'node:test'
import assert from 'node:assert/strict'
import { forecastFrames, planTrip, versionLabel } from '../src/planning.js'
import { sampleTrip } from '../src/sample.js'

test('hour 0 and hour 48 combine every route and omit missing weather without hiding Low', () => {
  const route = risk => ({
    heatmap: { points: [{ lat: 39, lon: -99 }], hour_offsets: [0, 48], risk: [risk] },
  })
  const frames = forecastFrames([route([4, null]), route([0, 3]), route([null, 1])])
  assert.equal(frames.length, 49)
  assert.deepEqual(frames[0].map(p => p.level), [0, 4])
  assert.deepEqual(frames[1], [])
  assert.deepEqual(frames[48].map(p => p.level), [1, 3])
})

test('the demo can show three routes and all 49 frames without external services', () => {
  const { plan } = sampleTrip()
  assert.equal(plan.routes.length, 3)
  assert.equal(plan.routes.filter(r => r.is_recommended).length, 1)
  const frames = forecastFrames(plan.routes)
  assert.ok(frames.every(frame => frame.length === 44))
  assert.notDeepEqual(frames[0], frames[48])
  assert.equal(plan.routes[2].checkpoints[8].risk.overall.label, 'Severe')
})

test('the Vite client sends local time as UTC and keeps the API ranking', async t => {
  const data = { routes: [{ route_id: 2 }, { route_id: 0 }], recommended_route_id: 2 }
  const { input } = sampleTrip()
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({ success: true, data }))
  assert.deepEqual(await planTrip(input), data)
  const [url, options] = request.mock.calls[0].arguments
  assert.equal(url, '/api/routes/plan/')
  assert.equal(options.method, 'POST')
  assert.deepEqual(JSON.parse(options.body), {
    origin: input.origin, destination: input.destination,
    departure_datetime: new Date(input.departure).toISOString(),
    load_weight_lb: 28000, sampling_interval_miles: 50, rest_breaks: true,
  })
})

test('rest stops can be turned off for the request', async t => {
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({ success: true, data: { routes: [] } }))
  await planTrip({ ...sampleTrip().input, restBreaks: false })
  assert.equal(JSON.parse(request.mock.calls[0].arguments[1].body).rest_breaks, false)
})

test('DRF validation failures show the specific reason', async t => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    success: false, error: { code: 'validation_error', details: { departure_datetime: ['Choose a future time.'] } },
  }, { status: 400 }))
  await assert.rejects(planTrip(sampleTrip().input), /Choose a future time/)
})

test('non-JSON gateway failures give a readable retry message', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response('Bad gateway', { status: 502 }))
  await assert.rejects(planTrip(sampleTrip().input), /unavailable/)
})

test('version label shows the release and short commit', () => {
  assert.equal(versionLabel({ version: '1.2.0', commit: 'abc1234' }), 'v1.2.0 · abc1234')
  assert.equal(versionLabel({ version: '1.2.0', commit: 'unknown' }), 'v1.2.0')
  assert.equal(versionLabel(null), '')
})
