import test from 'node:test'
import assert from 'node:assert/strict'
import { MAX_RECENT, POPULAR_PLACES, quickPlaces, recentPlaces, rememberPlace } from '../src/places.js'

function memoryStorage(initial = {}) {
  const data = { ...initial }
  return { getItem: key => data[key] ?? null, setItem: (key, value) => { data[key] = value } }
}

test('before typing, recent places come first, then popular hubs without duplicates', () => {
  const recent = [{ label: 'Reno, Nevada, United States', lat: 39.5, lon: -119.8 }]
  const items = quickPlaces('', recent)
  assert.equal(items[0].group, 'Recent')
  assert.equal(items[0].label, 'Reno, Nevada, United States')
  assert.equal(items.filter(item => item.label.startsWith('Reno')).length, 1)
  assert.equal(items.length, POPULAR_PLACES.length)
})

test('one or two typed letters filter the quick picks', () => {
  const labels = quickPlaces('wy').map(item => item.label)
  assert.deepEqual(labels, ['Cheyenne, Wyoming, United States', 'Rock Springs, Wyoming, United States'])
})

test('recent places are remembered newest first, capped and validated', () => {
  const storage = memoryStorage()
  for (let i = 0; i < MAX_RECENT + 2; i++) rememberPlace({ label: 'Place ' + i, lat: 40, lon: -100 + i }, storage)
  rememberPlace({ label: 'Place 3', lat: 40, lon: -97 }, storage)
  rememberPlace({ label: 'Bad', lat: 'x', lon: 0 }, storage)
  const labels = recentPlaces(storage).map(item => item.label)
  assert.equal(labels.length, MAX_RECENT)
  assert.equal(labels[0], 'Place 3')
  assert.ok(!labels.includes('Bad'))
  assert.deepEqual(recentPlaces(memoryStorage({ 'skyhaul.recentPlaces': 'not json' })), [])
})
