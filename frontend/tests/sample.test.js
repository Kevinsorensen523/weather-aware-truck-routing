import assert from 'node:assert/strict'
import test from 'node:test'
import { sampleTrip } from '../src/sample.js'

test('the sample heatmap matches each checkpoint at the hour the truck passes it', () => {
  for (const route of sampleTrip().plan.routes) {
    route.checkpoints.forEach((checkpoint, index) => {
      const hour = Math.round(checkpoint.elapsed_hours)
      assert.equal(route.heatmap.risk[index][hour], checkpoint.risk.overall.level,
        `${route.label} checkpoint ${index} at +${hour}h`)
    })
  }
})

test('the sample heatmap still changes over the 48 hours', () => {
  const { risk } = sampleTrip().plan.routes[0].heatmap
  assert.ok(risk.some(row => new Set(row).size > 1))
  assert.ok(risk.flat().every(level => level >= 0 && level <= 3))
})
