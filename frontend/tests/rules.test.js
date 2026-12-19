import test from 'node:test'
import assert from 'node:assert/strict'
import { criterionLabel, fetchRulesCheck, summarizeRules } from '../src/rules.js'

const report = {
  all_passed: false,
  sections: [
    { id: 'recommendation', cases: [{ passed: true }, { passed: true }] },
    { id: 'load', cases: [{ passed: false }] },
  ],
}

test('the summary counts passed and total checks', () => {
  assert.deepEqual(summarizeRules(report), { passed: 2, total: 3, allPassed: false })
})

test('criteria read as the brief words them', () => {
  assert.equal(criterionLabel('severe_miles'), 'Fewest Severe miles')
  assert.equal(criterionLabel('high_miles'), 'Fewest High miles')
  assert.equal(criterionLabel('average_risk'), 'Lowest average risk')
  assert.equal(criterionLabel('travel_time'), 'Shortest travel time')
  assert.equal(criterionLabel('only_eligible'), 'Only route without No Travel miles')
  assert.equal(criterionLabel('something_else'), 'something_else')
})

test('the report comes from the backend rules endpoint', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async url => {
    calls.push(url)
    return { ok: true, json: async () => ({ success: true, data: report }) }
  })
  assert.deepEqual(await fetchRulesCheck(), report)
  assert.deepEqual(calls, ['/api/rules/check/'])
})

test('a failed request is an error, not an empty report', async t => {
  t.mock.method(globalThis, 'fetch', async () => ({ ok: false, status: 502, json: async () => ({}) }))
  await assert.rejects(fetchRulesCheck(), /Rules check unavailable/)
})
