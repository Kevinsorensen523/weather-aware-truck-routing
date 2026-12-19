import test from 'node:test'
import assert from 'node:assert/strict'
import { departureWindow, planTrip, riskSegments } from '../src/planning.js'
import { canSuggest, placeLabel, placeQuery, suggestions, SuggestionLimitError } from '../src/places.js'
import { sampleTrip } from '../src/sample.js'

const chicago = { label: 'Chicago, Illinois, United States', lat: 41.8755616, lon: -87.6244212 }

test('suggest only for 3–100 characters of trimmed free text', () => {
  for (const text of [' ch ', 'a'.repeat(101), '40, -100', '-40.1,-100.23']) {
    assert.equal(canSuggest(text), false)
  }
  for (const text of [' chi ', 'a'.repeat(100), '1 Main St']) assert.equal(canSuggest(text), true)
})

test('selected stops retain their labels and precision, edits restore text queries', async t => {
  assert.equal(placeLabel(chicago), chicago.label)
  assert.equal(placeQuery(' Chicago Heights '), 'Chicago Heights')
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({ success: true, data: { routes: [] } }))
  const { input } = sampleTrip()
  await planTrip({ ...input, origin: chicago })
  await planTrip({ ...input, destination: chicago })
  const [first, second] = request.mock.calls.map(call => JSON.parse(call.arguments[1].body))
  assert.equal(first.origin, '41.8755616,-87.6244212')
  assert.equal(second.destination, first.origin)
  assert.equal(second.origin, input.origin)
})

test('US suggestions preserve backend order, escape input and forward the abort signal', async t => {
  const signal = new AbortController().signal
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({
    success: true, data: { suggestions: [chicago] },
  }))
  assert.deepEqual(await suggestions(' A & B ', signal), [chicago])
  const [url, options] = request.mock.calls[0].arguments
  assert.equal(url, '/api/places/suggest/?q=A+%26+B&limit=5')
  assert.equal(options.signal, signal)
})

test('arrival strip uses the more severe known endpoint and actual segment lengths', () => {
  const points = [null, null, 0, 3, 1].map((level, i) => ({
    mile: Math.min(i * 25, 81), risk: { overall: level == null ? null : { level } },
  }))
  const segments = riskSegments(points)
  assert.deepEqual(segments.map(segment => segment.level), [-1, 0, 3, 3])
  assert.deepEqual(segments.map(segment => segment.miles), [25, 25, 25, 6])
  assert.equal(segments[3].point, points[3])
})

test('departure bounds use the chosen US zone over a seven-day window', () => {
  const now = new Date('2026-01-30T14:05:00Z')
  assert.deepEqual(departureWindow(now), { min: '2026-01-30T08:05', max: '2026-02-06T08:05' })
})

test('429 blocks both fields until Retry-After expires', async t => {
  const now = Date.now()
  const clock = t.mock.method(Date, 'now', () => now)
  const request = t.mock.method(globalThis, 'fetch', async () =>
    new Response(null, { status: 429, headers: { 'Retry-After': '5' } }))
  await assert.rejects(suggestions('Chicago'), SuggestionLimitError)
  await assert.rejects(suggestions('Denver'), SuggestionLimitError)
  assert.equal(request.mock.callCount(), 1)
  clock.mock.mockImplementation(() => now + 5000)
  request.mock.mockImplementation(async () => Response.json({ success: true, data: { suggestions: [] } }))
  assert.deepEqual(await suggestions('Denver'), [])
})
