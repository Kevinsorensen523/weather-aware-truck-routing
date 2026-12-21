import { localTime } from './planning.js'
import { instant } from './timeZone.js'
import { MAX_RESTS } from './schedule.js'

export const tripLinkKeys = Object.freeze([
  'origin', 'origin_label', 'destination', 'destination_label', 'departure', 'load', 'interval', 'rest_breaks',
  'rest_route', 'rest_at',
])
const ROUTE_IDS = /^[0-2]$/
const MILE = /^\d+(?:\.\d+)?$/
const MINUTE_MS = 60000

function linkPlaceValue(place) {
  if (typeof place === 'string') return place
  if (Number.isFinite(place?.lat) && Number.isFinite(place?.lon)) return `${place.lat},${place.lon}`
  return ''
}

function linkPlaceLabel(place) {
  if (typeof place !== 'object' || !Number.isFinite(place?.lat) || !Number.isFinite(place?.lon)) return null
  return typeof place.label === 'string' && place.label.trim() ? place.label : linkPlaceValue(place)
}

export function buildTripLink(input, baseUrl) {
  const url = new URL(baseUrl)
  url.search = ''
  const values = {
    origin: linkPlaceValue(input.origin), origin_label: linkPlaceLabel(input.origin),
    destination: linkPlaceValue(input.destination), destination_label: linkPlaceLabel(input.destination),
    departure: instant(input.departure).toISOString(), load: String(input.load), interval: String(input.interval),
    rest_breaks: String(input.restBreaks ?? true),
    rest_route: input.restPlan?.miles?.length ? String(input.restPlan.routeId) : null,
    rest_at: input.restPlan?.miles?.length ? input.restPlan.miles.join(',') : null,
  }
  for (const key of tripLinkKeys) if (values[key] !== null) url.searchParams.set(key, values[key])
  return url.toString()
}

function readTripLinkParams(source) {
  if (source instanceof URL) return source.searchParams
  return new URL(source, 'https://skyhaul.invalid').searchParams
}

function sharedPlace(value, label) {
  const pair = /^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*$/.exec(value)
  if (!pair) return value
  const lat = Number(pair[1])
  const lon = Number(pair[2])
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? { label: label?.trim() || `${lat},${lon}`, lat, lon } : value
}

function validUtcIso(value) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$/.test(value)) return null
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return null
  const [year, month, day, hour, minute, second] = value.match(/\d+/g).map(Number)
  if (date.getUTCFullYear() !== year || date.getUTCMonth() + 1 !== month || date.getUTCDate() !== day
    || date.getUTCHours() !== hour || date.getUTCMinutes() !== minute || date.getUTCSeconds() !== second) return null
  return date
}

function localDateTime(date) {
  const minute = Math.floor(date.getTime() / MINUTE_MS) * MINUTE_MS
  return localTime(new Date(minute))
}

// Chosen rests are optional: a missing or broken pair is dropped, never an error.
function sharedRestPlan(params) {
  const route = params.get('rest_route') ?? ''
  const miles = (params.get('rest_at') ?? '').split(',')
  if (!ROUTE_IDS.test(route) || !miles.every(mile => MILE.test(mile)) || miles.length > MAX_RESTS) return null
  return { routeId: Number(route), miles: miles.map(Number) }
}

export function withoutTripLink(href) {
  const url = new URL(href)
  for (const key of tripLinkKeys) url.searchParams.delete(key)
  return url.pathname + (url.search || '') + url.hash
}

export function parseTripLink(source, now = new Date()) {
  const params = readTripLinkParams(source)
  const hasTripLink = tripLinkKeys.some(key => params.has(key))
  const input = { origin: '', destination: '', departure: '', load: '', interval: 25, restBreaks: true }
  const errors = {}

  for (const key of ['origin', 'destination']) {
    const value = params.get(key) ?? ''
    const labelValue = params.get(key + '_label')
    const label = key === 'origin' ? 'Origin' : 'Destination'
    if (!value.trim()) errors[key] = `${label}: Enter ${key === 'origin' ? 'an origin' : 'a destination'}.`
    else if (value.length > 200 || labelValue?.length > 200) errors[key] = `${label}: Use 200 characters or fewer.`
    else input[key] = sharedPlace(value, labelValue)
  }

  const departure = validUtcIso(params.get('departure') ?? '')
  if (!departure) errors.departure = 'Departure: Enter a valid UTC date and time.'
  else if (departure.getTime() < now.getTime()) errors.departure = 'Departure: Choose a future time.'
  else {
    const rounded = new Date(Math.floor(departure.getTime() / MINUTE_MS) * MINUTE_MS)
    if (rounded.getTime() < now.getTime()) errors.departure = 'Departure: Choose a future time.'
    else if (rounded.getTime() > now.getTime() + 7 * 86400000) errors.departure = 'Departure: Choose a time within the next 7 days.'
    else input.departure = localDateTime(rounded)
  }

  const loadText = params.get('load') ?? ''
  const normalizedLoad = loadText.trim()
  const load = Number(normalizedLoad)
  if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(normalizedLoad)
    || !Number.isFinite(load) || load < 0 || load > 80000) errors.load = 'Load weight: Enter a number from 0 to 80,000 lb.'
  else input.load = loadText

  const intervalText = params.get('interval') ?? ''
  if (!/^(10|25|50)$/.test(intervalText)) errors.interval = 'Sampling interval: Choose 10, 25 or 50 mi.'
  else input.interval = Number(intervalText)

  const restBreaks = params.get('rest_breaks')
  if (restBreaks !== 'true' && restBreaks !== 'false') errors.restBreaks = 'Rest breaks: Choose whether to include driver rest breaks.'
  else input.restBreaks = restBreaks === 'true'

  input.restPlan = sharedRestPlan(params)

  return { input, errors, hasTripLink }
}
