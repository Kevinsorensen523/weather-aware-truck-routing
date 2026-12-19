import test from 'node:test'
import assert from 'node:assert/strict'
import { positionAlong, truckProgress } from '../src/planning.js'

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

test('truck progress follows forecast hours and stops at arrival', () => {
  const route = { duration_seconds: 10 * 3600 }
  assert.deepEqual(truckProgress(route, 0), { fraction: 0, arrived: false })
  assert.deepEqual(truckProgress(route, 5), { fraction: 0.5, arrived: false })
  assert.deepEqual(truckProgress(route, 12), { fraction: 1, arrived: true })
})

test('truck direction follows the whole trip, not each zigzag', () => {
  const eastWithJog = [[40, -100], [40, -99], [40.1, -99.2], [40, -98]]
  assert.equal(positionAlong(eastWithJog, 0.55).westbound, false)
  const west = [[40, -98], [40.1, -97.9], [40, -100]]
  assert.equal(positionAlong(west, 0.1).westbound, true)
})
