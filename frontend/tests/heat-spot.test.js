import assert from 'node:assert/strict'
import test from 'node:test'
import { forecastFrames, glowAt, glowDetails } from '../src/planning.js'

const route = {
  route_id: 1, label: 'Route B',
  checkpoints: [
    { mile: 0, eta: '2026-12-19T15:00:00Z', risk: { overall: { level: 0 } } },
    { mile: 100, eta: '2026-12-19T17:12:00Z', risk: { overall: { level: 0 } }, weather: { wind_mph: 13 } },
  ],
  heatmap: {
    hour_offsets: [0, 1, 2], hours: ['2026-12-19T15:00:00Z', '2026-12-19T16:00:00Z', '2026-12-19T17:00:00Z'],
    points: [{ lat: 44, lon: -123, mile: 0 }, { lat: 44.3, lon: -121.6, mile: 100 }],
    risk: [[0, 0, 0], [2, 1, 0]],
  },
}

test('heatmap frames remember which route point each glow comes from', () => {
  const frames = forecastFrames([route])
  assert.deepEqual(frames[0].find(spot => spot.level === 2), { lat: 44.3, lon: -121.6, level: 2, routeId: 1, point: 1 })
})

test('a click picks the nearest glow inside its radius, or nothing', () => {
  const spots = forecastFrames([route])[0]
  const pixels = ({ lat }) => ({ x: lat * 100, y: 0 })
  assert.equal(glowAt(spots, pixels, { x: 4428, y: 0 }, 20).point, 1)
  assert.equal(glowAt(spots, pixels, { x: 4300, y: 200 }, 20), null)
})

test('a glow tells the risk at the chosen hour and when the truck passes', () => {
  const details = glowDetails([route], { routeId: 1, point: 1 }, 0)
  assert.equal(details.route.label, 'Route B')
  assert.equal(details.mile, 100)
  assert.equal(details.level, 2)
  assert.equal(details.time, '2026-12-19T15:00:00Z')
  assert.equal(details.checkpoint.eta, '2026-12-19T17:12:00Z')
  assert.equal(details.passLevel, 0)
})
