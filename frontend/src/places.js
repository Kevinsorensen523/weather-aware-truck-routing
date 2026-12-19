// Both location fields share the same IP quota.
let retryAt = 0
export class SuggestionLimitError extends Error {}

export function canSuggest(value) {
  const query = value.trim()
  return query.length >= 3 && query.length <= 100 && !/^[+\d.,\s-]+$/.test(query)
}

export function placeQuery(place) {
  return typeof place === 'string' ? place.trim() : [place.lat, place.lon].join(',')
}

export function placeLabel(place) {
  return typeof place === 'string' ? place : place.label
}

export async function suggestions(text, signal) {
  const limited = 'Suggestions paused. You can still enter a location manually.'
  if (Date.now() < retryAt) throw new SuggestionLimitError(limited)

  const params = new URLSearchParams({ q: text.trim(), limit: '5' })
  const response = await fetch('/api/places/suggest/?' + params, { signal })
  if (response.status === 429) {
    const after = response.headers.get('Retry-After') || '60'
    const until = /^\d+$/.test(after) ? Date.now() + Number(after) * 1000 : Date.parse(after)
    retryAt = Math.max(retryAt, until || Date.now() + 60000)
    throw new SuggestionLimitError(limited)
  }
  if (!response.ok) throw new Error()
  const body = await response.json()
  if (!body.success || !Array.isArray(body.data?.suggestions)) throw new Error()
  return body.data.suggestions
}

export function stopName(place, fallback) {
  const label = placeLabel(place)
  if (/^[+\d.,\s-]+$/.test(label)) return fallback
  return label.split(',')[0].trim() || fallback
}

// Shown before typing: no API call, so they never use the suggestion quota.
const hub = (label, lat, lon) => ({ label, lat, lon })
export const POPULAR_PLACES = Object.freeze([
  hub('Chicago, Illinois, United States', 41.8781, -87.6298),
  hub('Denver, Colorado, United States', 39.7392, -104.9903),
  hub('Kansas City, Missouri, United States', 39.0997, -94.5786),
  hub('Dallas, Texas, United States', 32.7767, -96.797),
  hub('Atlanta, Georgia, United States', 33.749, -84.388),
  hub('Los Angeles, California, United States', 34.0522, -118.2437),
  hub('Seattle, Washington, United States', 47.6062, -122.3321),
  hub('Salt Lake City, Utah, United States', 40.7608, -111.891),
  hub('Sacramento, California, United States', 38.5816, -121.4944),
  hub('Reno, Nevada, United States', 39.5296, -119.8138),
  hub('Cheyenne, Wyoming, United States', 41.14, -104.8202),
  hub('Rock Springs, Wyoming, United States', 41.5875, -109.2029),
])

const RECENT_KEY = 'skyhaul.recentPlaces'
export const MAX_RECENT = 5

function isPlace(item) {
  return item && typeof item.label === 'string' && item.label.length <= 200
    && Number.isFinite(item.lat) && Math.abs(item.lat) <= 90
    && Number.isFinite(item.lon) && Math.abs(item.lon) <= 180
}

export function recentPlaces(storage = globalThis.localStorage) {
  try {
    const items = JSON.parse(storage?.getItem(RECENT_KEY) ?? '[]')
    return Array.isArray(items) ? items.filter(isPlace).slice(0, MAX_RECENT) : []
  } catch {
    return []
  }
}

export function rememberPlace(place, storage = globalThis.localStorage) {
  if (!isPlace(place)) return
  const { label, lat, lon } = place
  const next = [{ label, lat, lon }, ...recentPlaces(storage).filter(item => item.label !== label)]
  try { storage?.setItem(RECENT_KEY, JSON.stringify(next.slice(0, MAX_RECENT))) } catch { /* storage full or blocked */ }
}

// Recent places first, then popular hubs, filtered by what has been typed so far.
export function quickPlaces(text, recent = []) {
  const query = text.trim().toLowerCase()
  const seen = new Set()
  const pick = (items, group) => items
    .filter(item => !query || item.label.toLowerCase().includes(query))
    .filter(item => !seen.has(item.label) && seen.add(item.label))
    .map(item => ({ ...item, group }))
  return [...pick(recent, 'Recent'), ...pick(POPULAR_PLACES, 'Popular truck hubs')]
}
