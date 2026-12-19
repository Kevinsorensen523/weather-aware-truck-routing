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
