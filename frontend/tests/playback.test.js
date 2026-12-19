import test from 'node:test'
import assert from 'node:assert/strict'
import { HOUR_STEP_MS, PLAYBACK_SPEEDS, hourStepMs, nextSpeed } from '../src/planning.js'

test('playback starts at half the old pace: 1.8 s per trip hour', () => {
  assert.equal(PLAYBACK_SPEEDS[0], 1)
  assert.equal(HOUR_STEP_MS, 1800)
  assert.equal(hourStepMs(1), 1800)
})

test('speed can be raised up to 8x, then wraps back to 1x', () => {
  assert.deepEqual(PLAYBACK_SPEEDS, [1, 2, 4, 8])
  assert.equal(nextSpeed(1), 2)
  assert.equal(nextSpeed(4), 8)
  assert.equal(nextSpeed(8), 1)
  assert.equal(hourStepMs(8), 225)
})

test('an unknown speed falls back to the slowest', () => {
  assert.equal(nextSpeed(3), 1)
})
