import test from 'node:test'
import assert from 'node:assert/strict'
import { insufficientRoutesError, PlanValidationError, planTrip } from '../src/planning.js'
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

test('insufficient route mapping keeps the service message and reports the route count', () => {
  const error = insufficientRoutesError({
    message: 'Three distinct routes could not be found. Try a different origin or destination.',
    details: { required_routes: 3, found_routes: 1 },
  })
  assert.equal(error.message, 'Three distinct routes could not be found. Try a different origin or destination. Found 1 of 3.')
  assert.equal(error.fields.origin, undefined)
  assert.equal(error.fields.destination, undefined)
  assert.equal(error.general, error.message)
})

test('insufficient routes 422 is mapped as trip level feedback', async t => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    success: false, data: null,
    error: { code: 'insufficient_distinct_routes',
      message: 'Three distinct routes could not be found. Try a different origin or destination.',
      details: { required_routes: 3, found_routes: 1 } },
  }, { status: 422 }))
  await assert.rejects(planTrip(sampleTrip().input), error => {
    assert.equal(error.message, 'Three distinct routes could not be found. Try a different origin or destination. Found 1 of 3.')
    assert.deepEqual(error.fields, {})
    return true
  })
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

test('upstream failures become retryable service errors with friendly copy', async t => {
  const { PlanServiceError } = await import('../src/planning.js')
  const { input } = sampleTrip()
  for (const [status, code, pattern] of [
    [502, 'upstream_unavailable', /not responding/],
    [504, 'upstream_timeout', /too long/],
  ]) {
    t.mock.method(globalThis, 'fetch', async () => Response.json({
      success: false, data: null, error: { code, message: 'The weather service is unreachable.', details: {} },
    }, { status }))
    await assert.rejects(planTrip(input), error => {
      assert.ok(error instanceof PlanServiceError)
      assert.equal(error.kind, code)
      assert.match(error.message, pattern)
      assert.match(error.message, /trip is kept/)
      return true
    })
    t.mock.restoreAll()
  }
})

test('throttling uses Retry-After when present', async t => {
  const { PlanServiceError } = await import('../src/planning.js')
  t.mock.method(globalThis, 'fetch', async () => new Response(JSON.stringify({
    success: false, data: null, error: { code: 'throttled', message: 'Request was throttled.', details: {} },
  }), { status: 429, headers: { 'Content-Type': 'application/json', 'Retry-After': '42' } }))
  await assert.rejects(planTrip(sampleTrip().input), error => {
    assert.ok(error instanceof PlanServiceError)
    assert.equal(error.retryAfter, 42)
    assert.match(error.message, /about 42 s/)
    return true
  })
})

test('validation errors are not treated as temporary', async t => {
  const { PlanServiceError } = await import('../src/planning.js')
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    success: false, error: { code: 'validation_error', message: 'Invalid request.', details: { load_weight_lb: ['Too heavy.'] } },
  }, { status: 400 }))
  await assert.rejects(planTrip(sampleTrip().input), error => !(error instanceof PlanServiceError))
})

test('timeouts suggest a wider interval and unknown codes do not match prototype keys', async () => {
  const { PlanServiceError, serviceErrorFor } = await import('../src/planning.js')
  const timeout = new PlanServiceError('timeout')
  assert.match(timeout.message, /wider sampling interval/)
  assert.equal(serviceErrorFor(400, 'toString', null), null)
  assert.equal(serviceErrorFor(400, undefined, null), null)
  assert.equal(serviceErrorFor(503, 'toString', null).kind, 'server')
})
