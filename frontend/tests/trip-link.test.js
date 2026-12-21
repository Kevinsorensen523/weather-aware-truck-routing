import test from 'node:test'
import assert from 'node:assert/strict'
import { buildTripLink, parseTripLink, withoutTripLink } from '../src/tripLink.js'

const now = new Date('2026-07-31T00:00:00Z')

test('a shared departure is rounded to the whole minute for the time picker', () => {
  const parsed = parseTripLink('?origin=A&destination=B&departure=2026-08-01T12%3A30%3A45.678Z&load=1&interval=25&rest_breaks=true', now)
  assert.deepEqual(parsed.errors, {})
  assert.match(parsed.input.departure, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/)
})

test('a picked place keeps its name in the link', () => {
  const input = { origin: { label: 'Denver, Colorado, United States', lat: 39.74, lon: -104.99 },
    destination: 'Kansas City, MO', departure: '2026-08-01T12:30', load: '1', interval: 25, restBreaks: true }
  const url = new URL(buildTripLink(input, 'https://skyhaul.example/'))
  assert.equal(url.searchParams.get('origin'), '39.74,-104.99')
  assert.equal(url.searchParams.get('origin_label'), 'Denver, Colorado, United States')
  assert.equal(url.searchParams.has('destination_label'), false)
  assert.deepEqual(parseTripLink(url, now).input.origin, { label: 'Denver, Colorado, United States', lat: 39.74, lon: -104.99 })
})

test('coordinates without a label still show the coordinates', () => {
  const parsed = parseTripLink('?origin=39.74,-104.99&destination=B&departure=2026-08-01T12%3A30%3A00Z&load=1&interval=25&rest_breaks=true', now)
  assert.equal(parsed.input.origin.label, '39.74,-104.99')
})

test('using a link removes only the trip parameters from the address', () => {
  const clean = withoutTripLink('https://skyhaul.example/?origin=A&destination=B&origin_label=X&departure=d&load=1&interval=25&rest_breaks=true&utm=keep#top')
  assert.equal(clean, '/?utm=keep#top')
  assert.equal(withoutTripLink('https://skyhaul.example/?origin=A'), '/')
})

test('chosen rests travel in the link and come back as a rest plan', () => {
  const input = { origin: 'A', destination: 'B', departure: '2026-08-01T12:30', load: '1', interval: 25,
    restBreaks: true, restPlan: { routeId: 2, miles: [120.5, 300] } }
  const url = new URL(buildTripLink(input, 'https://skyhaul.example/'))
  assert.equal(url.searchParams.get('rest_route'), '2')
  assert.equal(url.searchParams.get('rest_at'), '120.5,300')
  assert.deepEqual(parseTripLink(url, now).input.restPlan, { routeId: 2, miles: [120.5, 300] })
})

test('a link without rests, or with broken ones, has no rest plan', () => {
  const base = '?origin=A&destination=B&departure=2026-08-01T12%3A30%3A00Z&load=1&interval=25&rest_breaks=true'
  assert.equal(parseTripLink(base, now).input.restPlan, null)
  assert.equal(parseTripLink(base + '&rest_route=7&rest_at=10', now).input.restPlan, null)
  assert.equal(parseTripLink(base + '&rest_route=1&rest_at=x', now).input.restPlan, null)
  assert.deepEqual(parseTripLink(base + '&rest_route=1&rest_at=10', now).errors, {})
  assert.equal(withoutTripLink('https://s.example/' + base + '&rest_route=1&rest_at=10'), '/')
})
