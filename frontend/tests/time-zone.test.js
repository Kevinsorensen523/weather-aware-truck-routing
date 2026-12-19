import assert from 'node:assert/strict'
import test from 'node:test'
import { DEFAULT_TIME_ZONE, TIME_ZONES, getTimeZone, instant, setTimeZone, wallTime, zoneLabel } from '../src/timeZone.js'
import { dateTime, departureWindow } from '../src/planning.js'

test('times default to US Central and only US zones can be chosen', () => {
  assert.equal(DEFAULT_TIME_ZONE, 'America/Chicago')
  assert.deepEqual(TIME_ZONES.map(zone => zone.id),
    ['America/Los_Angeles', 'America/Denver', 'America/Chicago', 'America/New_York'])
  assert.equal(setTimeZone('Asia/Jakarta'), false)
  assert.equal(getTimeZone(), DEFAULT_TIME_ZONE)
})

test('wall time and instant convert both ways in a chosen zone, across daylight saving', () => {
  assert.equal(wallTime(new Date('2026-12-19T15:00:00Z'), 'America/Chicago'), '2026-12-19T09:00')
  assert.equal(instant('2026-12-19T09:00', 'America/Chicago').toISOString(), '2026-12-19T15:00:00.000Z')
  assert.equal(instant('2026-07-01T09:00', 'America/Chicago').toISOString(), '2026-07-01T14:00:00.000Z')
  assert.equal(instant('2026-08-01T12:30:45.123', 'America/Los_Angeles').toISOString(), '2026-08-01T19:30:45.123Z')
})

test('the zone label names the zone and its UTC offset', () => {
  assert.equal(zoneLabel('America/Chicago', new Date('2026-12-19T15:00:00Z')), 'Central Time (CST, UTC−6)')
  assert.equal(zoneLabel('America/Chicago', new Date('2026-07-01T15:00:00Z')), 'Central Time (CDT, UTC−5)')
  assert.equal(zoneLabel('America/New_York', new Date('2026-12-19T15:00:00Z')), 'Eastern Time (EST, UTC−5)')
})

test('shown times and the departure picker follow the chosen zone', t => {
  t.after(() => setTimeZone(DEFAULT_TIME_ZONE))
  assert.equal(setTimeZone('America/Los_Angeles'), true)
  assert.match(dateTime.format(new Date('2026-12-19T15:00:00Z')), /Dec 19, 7:00\sAM PST/)
  assert.deepEqual(departureWindow(new Date('2026-12-19T15:00:00Z')), { min: '2026-12-19T07:00', max: '2026-12-26T07:00' })
})
