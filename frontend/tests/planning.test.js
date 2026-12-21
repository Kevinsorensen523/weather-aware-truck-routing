import test from 'node:test'
import assert from 'node:assert/strict'
import { forecastFrames, planTrip, versionLabel } from '../src/planning.js'
import { buildTripLink, parseTripLink } from '../src/tripLink.js'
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

test('share links round trip coordinates, place names, and every trip setting to minute precision', () => {
  const input = { origin: { label: 'A & B, City', lat: 39.1234567890123, lon: -104.9876543210987 },
    destination: { label: 'City / Station? #1', lat: -40.51234567890123, lon: 70.25123456789012 },
    departure: '2026-08-01T12:30:45.123', load: '28000.5', interval: 25, restBreaks: false }
  const link = buildTripLink(input, 'https://skyhaul.example/trip')
  const url = new URL(link)
  const parsed = parseTripLink(link, new Date('2026-07-31T00:00:00Z'))
  assert.deepEqual(parsed.errors, {})
  assert.equal(url.searchParams.get('origin'), '39.1234567890123,-104.9876543210987')
  assert.equal(url.searchParams.get('origin_label'), 'A & B, City')
  assert.equal(url.searchParams.get('destination'), '-40.51234567890123,70.25123456789012')
  assert.equal(url.searchParams.get('destination_label'), 'City / Station? #1')
  assert.equal(parsed.input.origin.label, input.origin.label)
  assert.equal(parsed.input.origin.lat, input.origin.lat)
  assert.equal(parsed.input.origin.lon, input.origin.lon)
  assert.equal(parsed.input.destination.label, input.destination.label)
  assert.equal(parsed.input.destination.lat, input.destination.lat)
  assert.equal(parsed.input.destination.lon, input.destination.lon)
  const minute = Math.floor(new Date(input.departure).getTime() / 60000) * 60000
  assert.equal(new Date(parsed.input.departure).getTime(), minute)
  assert.equal(parsed.input.load, input.load)
  assert.equal(parsed.input.interval, input.interval)
  assert.equal(parsed.input.restBreaks, false)
})

test('coordinate links keep supplied labels and fall back to coordinates when labels are missing', () => {
  const parsed = parseTripLink('?origin=39.1234567890123%2C-104.9876543210987&destination=-40.5%2C70.25&destination_label=Waypoint&departure=2026-08-01T12%3A30%3A00Z&load=10&interval=25&rest_breaks=true',
    new Date('2026-07-31T00:00:00Z'))
  assert.deepEqual(parsed.errors, {})
  assert.equal(parsed.input.origin.label, '39.1234567890123,-104.9876543210987')
  assert.equal(parsed.input.destination.label, 'Waypoint')
})

test('share link parsing ignores unknown parameters and decodes encoded values', () => {
  const parsed = parseTripLink('?origin=New+York+%26+Newark&destination=Rue+de+%C3%89cole&departure=2026-08-01T12%3A30%3A00.000Z&load=10&interval=50&rest_breaks=true&extra=nope',
    new Date('2026-07-31T00:00:00Z'))
  assert.deepEqual(parsed.errors, {})
  assert.equal(parsed.input.origin, 'New York & Newark')
  assert.equal(parsed.input.destination, 'Rue de École')
  assert.equal(parsed.input.load, '10')
})

test('share links report missing and malformed values and preserve past departure validation', () => {
  const parsed = parseTripLink('?origin=A&destination=B&departure=2025-01-01T00%3A00%3A00Z&load=NaN&interval=not-a-number&rest_breaks=yes',
    new Date('2026-01-01T00:00:00Z'))
  assert.equal(parsed.errors.departure, 'Departure: Choose a future time.')
  assert.match(parsed.errors.load, /Load weight:/)
  assert.match(parsed.errors.interval, /Sampling interval:/)
  assert.match(parsed.errors.restBreaks, /rest breaks/i)
  assert.equal(parsed.input.origin, 'A')
  const missing = parseTripLink('?origin=A', new Date('2026-01-01T00:00:00Z'))
  assert.ok(missing.errors.destination)
  assert.ok(missing.errors.departure)
  assert.ok(missing.errors.load)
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

test('the Vite client sends the US-zone departure as UTC and keeps the API ranking', async t => {
  const data = { routes: [{ route_id: 2 }, { route_id: 0 }], recommended_route_id: 2 }
  const input = { ...sampleTrip().input, departure: '2026-12-19T09:00' }
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({ success: true, data }))
  assert.deepEqual(await planTrip(input), data)
  const [url, options] = request.mock.calls[0].arguments
  assert.equal(url, '/api/routes/plan/')
  assert.equal(options.method, 'POST')
  assert.deepEqual(JSON.parse(options.body), {
    origin: input.origin, destination: input.destination,
    // 9:00 AM US Central (the default zone) is 15:00 UTC in December.
    departure_datetime: '2026-12-19T15:00:00.000Z',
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

test('chosen rests go to the API only when there are some', async t => {
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({ success: true, data: { routes: [] } }))
  await planTrip({ ...sampleTrip().input, restPlan: { routeId: 1, miles: [120.5] } })
  await planTrip({ ...sampleTrip().input, restPlan: null })
  assert.deepEqual(JSON.parse(request.mock.calls[0].arguments[1].body).rest_plan, { route_id: 1, rest_miles: [120.5] })
  assert.equal('rest_plan' in JSON.parse(request.mock.calls[1].arguments[1].body), false)
})
