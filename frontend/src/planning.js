import { placeQuery } from './places.js'

export const levels = ['Low', 'Moderate', 'High', 'Severe', 'No Travel']
export const colors = ['#36d6a2', '#f9cb54', '#ff893c', '#ff5364', '#da68ee']
export const routeColors = ['#389bff', '#af91ff', '#42cddd']
export const dateTime = new Intl.DateTimeFormat('en-US', {
  month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
})

export function localTime(date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

export function duration(seconds) {
  const minutes = Math.round(seconds / 60)
  return Math.floor(minutes / 60) + 'h ' + minutes % 60 + 'm'
}

export function forecastFrames(routes) {
  // Transpose the API's [point][hour] matrix once per plan.
  const frames = Array.from({ length: 49 }, () => [])
  for (const { heatmap } of routes) {
    heatmap.points.forEach(({ lat, lon }, point) => {
      heatmap.hour_offsets.forEach((hour, index) => {
        const level = heatmap.risk[point][index]
        if (colors[level]) frames[hour].push({ lat, lon, level })
      })
    })
  }
  return frames.map(frame => frame.sort((a, b) => a.level - b.level))
}

const fieldNames = {
  origin: ['origin', 'Origin'],
  destination: ['destination', 'Destination'],
  departure_datetime: ['departure', 'Departure'],
  load_weight_lb: ['load', 'Load weight'],
  sampling_interval_miles: ['interval', 'Sampling interval'],
}

export class PlanValidationError extends Error {
  constructor(error) {
    const fields = {}
    const general = []
    for (const [name, values] of Object.entries(error.details ?? {})) {
      const field = Object.hasOwn(fieldNames, name) && fieldNames[name]
      const text = Array.isArray(values) ? values.join(' ') : String(values)
      if (field) fields[field[0]] = field[1] + ': ' + text
      else if (name === 'non_field_errors') general.push(text)
    }
    const summary = [...general, ...Object.values(fields)].join(' ')
    super(summary || error.message)
    this.fields = fields
    this.general = summary ? general.join(' ') : error.message
  }
}

const serviceMessages = {
  upstream_unavailable: 'A public routing, geocoding or weather service is not responding right now.',
  upstream_timeout: 'A public routing, geocoding or weather service took too long to answer.',
  throttled: 'Too many plans were requested in a short time.',
  network: 'Cannot reach the route service. Check your connection.',
  timeout: 'Planning took longer than 90 seconds. A wider sampling interval (25 or 50 mi) checks fewer points and is faster.',
  server: 'The route service is temporarily unavailable.',
}

// Temporary failures: the trip itself is fine, so the UI offers a retry with
// the same inputs instead of reopening the form.
export class PlanServiceError extends Error {
  constructor(kind, retryAfter = null) {
    const wait = retryAfter ? `Try again in about ${retryAfter} s.`
      : kind === 'timeout' ? 'Your trip is kept; edit it or try again.' : 'Your trip is kept, so you can try again.'
    super((serviceMessages[kind] ?? serviceMessages.server) + ' ' + wait)
    this.kind = kind
    this.retryAfter = retryAfter
  }
}

export function serviceErrorFor(status, code, retryAfterHeader) {
  if (Object.hasOwn(serviceMessages, code ?? '')) {
    const seconds = Number.parseInt(retryAfterHeader, 10)
    return new PlanServiceError(code, Number.isFinite(seconds) && seconds > 0 ? seconds : null)
  }
  if (status >= 500) return new PlanServiceError('server')
  return null
}

export async function planTrip(input, signal) {
  const response = await fetch('/api/routes/plan/', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, signal,
    body: JSON.stringify({
      origin: placeQuery(input.origin), destination: placeQuery(input.destination),
      departure_datetime: new Date(input.departure).toISOString(),
      load_weight_lb: Number(input.load), sampling_interval_miles: input.interval,
    }),
  })
  const body = await response.json().catch(() => null)
  if (!response.ok || !body?.success || !Array.isArray(body.data?.routes)) {
    const error = body?.error
    if (['validation_error', 'too_many_checkpoints', 'location_not_found'].includes(error?.code)) {
      throw new PlanValidationError(error)
    }
    const service = serviceErrorFor(response.status, error?.code, response.headers.get('Retry-After'))
    if (service) throw service
    throw new Error(error?.message || 'The route service is unavailable. Please try again.')
  }
  return body.data
}

export const unknown = '#94a3b8'

export function riskSegments(points) {
  return points.slice(1).map((end, i) => {
    const start = points[i]
    const a = start.risk.overall?.level ?? -1
    const b = end.risk.overall?.level ?? -1
    return {
      miles: end.mile - start.mile, from: start.mile, to: end.mile,
      level: Math.max(a, b), point: a > b ? start : end,
    }
  })
}

export function departureWindow(now) {
  return {
    min: localTime(now),
    max: localTime(new Date(now.getTime() + 7 * 86400000)),
  }
}
