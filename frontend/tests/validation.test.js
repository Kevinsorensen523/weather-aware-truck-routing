import test from 'node:test'
import assert from 'node:assert/strict'
import { PlanValidationError, planTrip } from '../src/planning.js'
import { sampleTrip } from '../src/sample.js'

test('validation names the controls while retaining form-level errors', () => {
  const error = new PlanValidationError({ details: {
    non_field_errors: ['Use different locations.'], load_weight_lb: ['Too heavy.'],
    departure_datetime: ['Too early.'], origin: ['Required.'], destination: ['Too long.'],
  } })
  assert.deepEqual(error.fields, { load: 'Load weight: Too heavy.', departure: 'Departure: Too early.',
    origin: 'Origin: Required.', destination: 'Destination: Too long.' })
  assert.equal(error.general, 'Use different locations.')
})

test('422 maps to the interval control without leaking numeric metadata or retrying', async t => {
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({
    success: false, error: { code: 'too_many_checkpoints', message: 'Limit exceeded.',
      details: { sampling_interval_miles: ['Choose 25 mi.'], max_checkpoints: 150, required_checkpoints: 200 } },
  }, { status: 422 }))
  const { input } = sampleTrip()
  input.interval = 10
  await assert.rejects(planTrip(input), error => {
    assert.deepEqual(error.fields, { interval: 'Sampling interval: Choose 25 mi.' })
    assert.equal(error.message, error.fields.interval)
    return true
  })
  assert.equal(input.interval, 10)
  assert.equal(request.mock.callCount(), 1)
})

test('a legacy location miss keeps the form message without guessing a field from query', async t => {
  const { input } = sampleTrip()
  const message = 'Could not find that location.'
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    success: false, error: { code: 'location_not_found', message, details: { query: input.origin } },
  }, { status: 422 }))
  await assert.rejects(planTrip(input), error => {
    assert.ok(error instanceof PlanValidationError)
    assert.deepEqual(error.fields, {})
    assert.equal(error.general, message)
    return true
  })
})
