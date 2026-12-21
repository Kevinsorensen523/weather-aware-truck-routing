import test from 'node:test'
import assert from 'node:assert/strict'
import { addRest, MAX_RESTS, removeRest, restChoices, restPlanBody, tripSchedule } from '../src/schedule.js'

const route = {
  route_id: 2,
  arrival_eta: '2026-12-22T15:00:00Z',
  checkpoints: [
    { mile: 0, eta: '2026-12-21T18:00:00Z', road: 'I-25', risk: { overall: { level: 0 } } },
    { mile: 300, eta: '2026-12-22T00:00:00Z', road: 'I-25', risk: { overall: { level: 3 } } },
    { mile: 600, eta: '2026-12-22T15:00:00Z', road: 'I-80', risk: { overall: null } },
  ],
  rest_stops: [
    { kind: 'rest', mile: 400, road: 'I-80', starts: '2026-12-22T04:00:00Z', ends: '2026-12-22T14:00:00Z', planned: true },
    { kind: 'break', mile: 250, road: 'I-25', starts: '2026-12-22T02:00:00Z', ends: '2026-12-22T02:30:00Z' },
  ],
}

test('the schedule alternates driving and stops, in time order, ending on arrival', () => {
  const legs = tripSchedule(route)
  assert.deepEqual(legs.map(l => l.type), ['drive', 'break', 'drive', 'rest', 'drive'])
  assert.deepEqual(legs.map(l => [l.fromMile, l.toMile]), [[0, 250], [250, 250], [250, 400], [400, 400], [400, 600]])
  assert.equal(legs[0].seconds, 8 * 3600)
  assert.equal(legs[2].from, '2026-12-22T02:30:00Z')
  assert.equal(legs[3].planned, true)
  assert.equal(legs[4].from, '2026-12-22T14:00:00Z')
  assert.equal(legs[4].to, '2026-12-22T15:00:00Z')
  assert.equal(legs[4].seconds, 3600)
})

test('a trip without stops is one driving leg', () => {
  const legs = tripSchedule({ ...route, rest_stops: [] })
  assert.equal(legs.length, 1)
  assert.equal(legs[0].seconds, 21 * 3600)
})

test('rest choices are the checkpoints between origin and destination', () => {
  const choices = restChoices(route)
  assert.deepEqual(choices.map(c => c.mile), [300])
  assert.equal(choices[0].road, 'I-25')
  assert.equal(choices[0].level, 3)
})

test('adding rests keeps them in mile order, without duplicates, up to the limit', () => {
  let plan = addRest(null, 2, 300)
  assert.deepEqual(plan, { routeId: 2, miles: [300] })
  plan = addRest(plan, 2, 120)
  assert.deepEqual(plan.miles, [120, 300])
  assert.equal(addRest(plan, 2, 300), plan)
  for (const mile of [10, 20, 30, 40]) plan = addRest(plan, 2, mile)
  assert.equal(plan.miles.length, MAX_RESTS)
})

test('a rest on another route starts a new plan and the old one is not changed', () => {
  const plan = addRest(null, 2, 300)
  const other = addRest(plan, 0, 50)
  assert.deepEqual(other, { routeId: 0, miles: [50] })
  assert.deepEqual(plan, { routeId: 2, miles: [300] })
})

test('removing the last rest clears the plan', () => {
  const plan = addRest(addRest(null, 2, 300), 2, 100)
  assert.deepEqual(removeRest(plan, 100), { routeId: 2, miles: [300] })
  assert.equal(removeRest({ routeId: 2, miles: [300] }, 300), null)
})

test('the API body uses route_id and rest_miles, or null', () => {
  assert.deepEqual(restPlanBody({ routeId: 1, miles: [12.5] }), { route_id: 1, rest_miles: [12.5] })
  assert.equal(restPlanBody(null), null)
  assert.equal(restPlanBody({ routeId: 1, miles: [] }), null)
})
