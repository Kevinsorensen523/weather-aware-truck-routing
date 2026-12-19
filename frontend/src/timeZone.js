// Every time in the app is shown, and the departure is entered, in one US time zone.
export const TIME_ZONES = Object.freeze([
  { id: 'America/Los_Angeles', name: 'Pacific Time' },
  { id: 'America/Denver', name: 'Mountain Time' },
  { id: 'America/Chicago', name: 'Central Time' },
  { id: 'America/New_York', name: 'Eastern Time' },
])
export const DEFAULT_TIME_ZONE = 'America/Chicago'
const STORAGE_KEY = 'skyhaul.timeZone'
const MINUTE_MS = 60000
const WALL_RE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?$/

let current = DEFAULT_TIME_ZONE
const formats = new Map()

const isZone = id => TIME_ZONES.some(zone => zone.id === id)

export function getTimeZone() {
  return current
}

// Returns false, and keeps the current zone, for anything but a listed US zone.
export function setTimeZone(id) {
  if (!isZone(id)) return false
  current = id
  return true
}

export function loadTimeZone(storage = globalThis.localStorage) {
  try {
    const saved = storage?.getItem(STORAGE_KEY)
    if (saved) setTimeZone(saved)
  } catch {
    // Storage can be blocked; the default zone still works.
  }
  return current
}

export function saveTimeZone(id, storage = globalThis.localStorage) {
  try {
    storage?.setItem(STORAGE_KEY, id)
  } catch {
    // Not saved across visits when storage is blocked.
  }
}

// One cached Intl formatter per option set and zone.
export function zoneFormat(options, zone = current) {
  const key = zone + JSON.stringify(options)
  if (!formats.has(key)) formats.set(key, new Intl.DateTimeFormat('en-US', { ...options, timeZone: zone }))
  return formats.get(key)
}

function parts(date, zone) {
  const fields = zoneFormat({ year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit',
    minute: '2-digit', second: '2-digit', hourCycle: 'h23' }, zone).formatToParts(date)
  return Object.fromEntries(fields.map(({ type, value }) => [type, value]))
}

// Minutes the zone's clock is ahead of UTC at a moment.
function offsetMinutes(date, zone) {
  const p = parts(date, zone)
  const asUtc = Date.UTC(+p.year, p.month - 1, +p.day, +p.hour, +p.minute, +p.second)
  return Math.round((asUtc - Math.floor(date.getTime() / 1000) * 1000) / MINUTE_MS)
}

// "YYYY-MM-DDTHH:mm" as a datetime-local input shows the moment in the zone.
export function wallTime(date, zone = current) {
  const p = parts(date, zone)
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`
}

// The moment a datetime-local value stands for in the zone.
export function instant(wall, zone = current) {
  const match = WALL_RE.exec(wall ?? '')
  if (!match) return new Date(NaN)
  const [, y, mo, d, h, mi, s = '0', ms = '0'] = match
  const guess = Date.UTC(+y, mo - 1, +d, +h, +mi, +s, +ms.padEnd(3, '0'))
  // A second pass settles the offset when the guess lands across a daylight-saving change.
  const first = guess - offsetMinutes(new Date(guess), zone) * MINUTE_MS
  return new Date(guess - offsetMinutes(new Date(first), zone) * MINUTE_MS)
}

// "Central Time (CST, UTC−6)" at a moment, so daylight saving shows.
export function zoneLabel(zone = current, date = new Date()) {
  const name = TIME_ZONES.find(z => z.id === zone)?.name ?? zone
  const short = zoneFormat({ timeZoneName: 'short' }, zone).formatToParts(date)
    .find(part => part.type === 'timeZoneName')?.value
  const minutes = offsetMinutes(date, zone)
  const hours = Math.abs(minutes) / 60
  const offset = 'UTC' + (minutes < 0 ? '−' : '+') + (Number.isInteger(hours) ? hours : hours.toFixed(1))
  return `${name} (${short}, ${offset})`
}
