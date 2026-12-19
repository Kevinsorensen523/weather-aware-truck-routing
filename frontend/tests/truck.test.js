import test from 'node:test'
import assert from 'node:assert/strict'
import { majorRoads, positionAlong, roadAt, secondsAtHour, sliceAlong, truckAt, truckProgress } from '../src/planning.js'

const line = [[40, -100], [40, -99], [40, -98]]

test('truck position interpolates along the route by distance', () => {
  assert.deepEqual(positionAlong(line, 0), { lat: 40, lon: -100, westbound: false })
  const middle = positionAlong(line, 0.5)
  assert.ok(Math.abs(middle.lon + 99) < 1e-9)
  const end = positionAlong(line, 1)
  assert.ok(Math.abs(end.lon + 98) < 1e-9)
  assert.equal(positionAlong([...line].reverse(), 0.25).westbound, true)
})

test('truck position is clamped and tolerates empty or single-point geometry', () => {
  assert.equal(positionAlong([], 0.5), null)
  assert.deepEqual(positionAlong([[40, -100]], 0.5), { lat: 40, lon: -100, westbound: false })
  assert.ok(Math.abs(positionAlong(line, 2).lon + 98) < 1e-9)
  assert.ok(Math.abs(positionAlong(line, -1).lon + 100) < 1e-9)
})

const T0 = Date.parse('2026-12-19T06:00:00Z')
const iso = hours => new Date(T0 + hours * 3600000).toISOString()
// 0–100 mi in 2 h, a 30-min break at mile 100, then 100–160 mi in 1 h.
const trip = {
  checkpoints: [{ mile: 0, eta: iso(0) }, { mile: 50, eta: iso(1) }, { mile: 100, eta: iso(2) }, { mile: 160, eta: iso(3.5) }],
  rest_stops: [{ kind: 'break', mile: 100, starts: iso(2), ends: iso(2.5) }],
  heatmap: { hours: [iso(0), iso(1), iso(2), iso(3), iso(4)] },
  roads: [{ road: 'Main St', from_mile: 0, to_mile: 2, miles: 2 }, { road: 'I-70', from_mile: 2, to_mile: 160, miles: 158 }],
}

test('truck follows the ETAs, not one average speed', () => {
  assert.equal(truckAt(trip, 0).mile, 0)
  assert.equal(truckAt(trip, 1800).mile, 25)
  assert.equal(truckAt(trip, 3 * 3600).mile, 130)
  assert.deepEqual(truckAt(trip, 5 * 3600), { mile: 160, fraction: 1, arrived: true, stop: null })
})

test('truck stands still during a rest stop', () => {
  const resting = truckAt(trip, 2.25 * 3600)
  assert.equal(resting.mile, 100)
  assert.equal(resting.stop.kind, 'break')
  assert.equal(truckAt(trip, 2.5 * 3600 + 1).stop, null)
})

test('forecast hours map to seconds after departure', () => {
  assert.equal(secondsAtHour(trip, 3), 3 * 3600)
  assert.deepEqual(truckProgress(trip, 4), { fraction: 1, arrived: true })
  assert.equal(truckProgress({ checkpoints: [] }, 2).fraction, 0)
})

test('road helpers find the road at a mile and hide short connectors', () => {
  assert.equal(roadAt(trip, 1), 'Main St')
  assert.equal(roadAt(trip, 90), 'I-70')
  assert.equal(roadAt({}, 3), '')
  assert.deepEqual(majorRoads(trip.roads).map(r => r.road), ['I-70'])
})

test('a road slice follows the route geometry', () => {
  const slice = sliceAlong(line, 0.25, 0.75)
  assert.equal(slice.length, 3)
  assert.ok(Math.abs(slice[0][1] + 99.5) < 1e-9)
  assert.deepEqual(slice[1], [40, -99])
  assert.ok(Math.abs(slice[2][1] + 98.5) < 1e-9)
})

test('truck direction follows the whole trip, not each zigzag', () => {
  const eastWithJog = [[40, -100], [40, -99], [40.1, -99.2], [40, -98]]
  assert.equal(positionAlong(eastWithJog, 0.55).westbound, false)
  const west = [[40, -98], [40.1, -97.9], [40, -100]]
  assert.equal(positionAlong(west, 0.1).westbound, true)
})
