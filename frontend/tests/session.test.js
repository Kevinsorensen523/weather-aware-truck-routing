import test from 'node:test'
import assert from 'node:assert/strict'
import { loadTrip, saveTrip } from '../src/session.js'
import { sampleTrip } from '../src/sample.js'

function memoryStorage(initial = {}) {
  const data = { ...initial }
  return {
    getItem: key => (key in data ? data[key] : null),
    setItem: (key, value) => { data[key] = String(value) },
    data,
  }
}

test('a shown trip survives a save and load round trip', () => {
  const storage = memoryStorage()
  const trip = sampleTrip()
  saveTrip(trip, storage)
  assert.deepEqual(loadTrip(storage), JSON.parse(JSON.stringify(trip)))
})

test('the welcome screen and a plan still loading are not saved', () => {
  const storage = memoryStorage()
  saveTrip({ input: {}, plan: { routes: [], welcome: true } }, storage)
  saveTrip({ input: {}, plan: { routes: [] } }, storage)
  assert.equal(loadTrip(storage), null)
})

test('a newer trip replaces the saved one', () => {
  const storage = memoryStorage()
  saveTrip(sampleTrip(), storage)
  const next = { input: { origin: 'Chicago, IL' }, plan: { routes: [{ route_id: 2 }] } }
  saveTrip(next, storage)
  assert.deepEqual(loadTrip(storage), next)
})

test('broken or foreign saved data starts fresh', () => {
  for (const raw of ['{not json', '"text"', '{"input":{}}', '{"input":{},"plan":{"routes":"x"}}']) {
    const storage = memoryStorage()
    storage.setItem('skyhaul.trip', raw)
    assert.equal(loadTrip(storage), null)
  }
})

test('storage that is full or blocked never breaks the page', () => {
  const blocked = { getItem() { throw new Error('denied') }, setItem() { throw new Error('quota') } }
  assert.doesNotThrow(() => saveTrip(sampleTrip(), blocked))
  assert.equal(loadTrip(blocked), null)
  assert.equal(loadTrip(undefined), null)
})
