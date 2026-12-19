import assert from 'node:assert/strict'
import test from 'node:test'
import { avoidWindows, pointWindows } from '../src/avoid.js'

const hours = Array.from({ length: 6 }, (_, h) => new Date(Date.UTC(2026, 11, 19, 15 + h)).toISOString())
const route = (risk, etas) => ({
  roads: [{ road: 'US-20', from_mile: 0, to_mile: 200 }],
  checkpoints: [0, 50, 100, 150].map((mile, i) => ({ mile, eta: etas[i] })),
  heatmap: { hour_offsets: [0, 1, 2, 3, 4, 5], hours, points: [0, 50, 100, 150].map(mile => ({ mile })), risk },
})

test('neighbouring risky points with overlapping hours become one window', () => {
  const windows = avoidWindows(route([
    [0, 0, 0, 0, 0, 0],
    [0, 2, 2, 0, 0, 0],
    [0, 0, 3, 3, 0, 0],
    [0, 0, 0, 0, 0, 0],
  ], [hours[0], hours[0], hours[5], hours[5]]))
  assert.equal(windows.length, 1)
  assert.deepEqual(windows[0], { fromMile: 50, toMile: 100, road: 'US-20', level: 3,
    start: hours[1], end: hours[4], onPlan: false })
})

test('separate stretches or times stay separate, sorted by start', () => {
  const windows = avoidWindows(route([
    [0, 0, 0, 0, 2, 2],
    [0, 0, 0, 0, 0, 0],
    [2, 0, 0, 0, 0, 0],
    [0, 0, 0, 0, 0, 0],
  ], [hours[0], hours[1], hours[2], hours[3]]))
  assert.deepEqual(windows.map(w => [w.fromMile, w.start]), [[100, hours[0]], [0, hours[4]]])
})

test('a window is on the plan when the truck reaches one of its points while it is risky', () => {
  const windows = avoidWindows(route([
    [0, 0, 0, 0, 0, 0],
    [0, 0, 0, 0, 0, 0],
    [0, 0, 2, 2, 0, 0],
    [0, 0, 0, 0, 0, 0],
  ], [hours[0], hours[1], '2026-12-19T17:20:00.000Z', hours[4]]))
  assert.equal(windows[0].onPlan, true)
})

test('Moderate and unknown hours are never windows', () => {
  assert.deepEqual(avoidWindows(route([[1, 1, 1, 1, 1, 1], [null, null, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0]],
    [hours[0], hours[1], hours[2], hours[3]])), [])
  assert.deepEqual(avoidWindows({ checkpoints: [] }), [])
})

test('a single point lists only its own High or worse hours, not its whole stretch', () => {
  const r = route([
    [0, 0, 0, 0, 0, 0],
    [2, 2, 0, 0, 0, 0],
    [0, 3, 3, 3, 0, 0],
    [0, 0, 0, 0, 0, 0],
  ], [hours[0], hours[0], hours[0], hours[0]])
  assert.deepEqual(pointWindows(r, 1), [{ level: 2, start: hours[0], end: hours[2] }])
  assert.deepEqual(pointWindows(r, 2), [{ level: 3, start: hours[1], end: hours[4] }])
  assert.deepEqual(pointWindows(r, 3), [])
})
