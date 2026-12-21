import { placeQuery } from './places.js'
import { restPlanBody } from './schedule.js'
import { instant, wallTime, zoneFormat } from './timeZone.js'

export const levels = ['Low', 'Moderate', 'High', 'Severe', 'No Travel']
export const colors = ['#36d6a2', '#f9cb54', '#ff893c', '#ff5364', '#da68ee']
export const routeColors = ['#389bff', '#af91ff', '#42cddd']
// Formatters in the chosen US time zone (see timeZone.js), looked up on each call.
const zoned = options => ({ format: date => zoneFormat(options).format(date) })
export const dateTime = zoned({ month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short' })

// A datetime-local value for the moment, in the chosen zone.
export function localTime(date) {
  return wallTime(date)
}

export function duration(seconds) {
  const minutes = Math.round(seconds / 60)
  return Math.floor(minutes / 60) + 'h ' + minutes % 60 + 'm'
}

// Last forecast hour on the map timeline: 48 h, or longer for long trips (set by the API).
export function forecastSpan(routes) {
  return Math.max(48, ...routes.map(route => route.heatmap?.hour_offsets?.at(-1) ?? 0))
}

// Slider ticks: every 6 h up to 48 h, then wider so the labels never crowd.
export function forecastTicks(span) {
  const step = span <= 48 ? 6 : span <= 96 ? 12 : 24
  return Array.from({ length: Math.floor(span / step) + 1 }, (_, i) => i * step)
}

export function forecastFrames(routes) {
  // Transpose the API's [point][hour] matrix once per plan.
  const frames = Array.from({ length: forecastSpan(routes) + 1 }, () => [])
  for (const { heatmap, route_id: routeId } of routes) {
    heatmap.points.forEach(({ lat, lon }, point) => {
      heatmap.hour_offsets.forEach((hour, index) => {
        const level = heatmap.risk[point][index]
        if (colors[level]) frames[hour].push({ lat, lon, level, routeId, point })
      })
    })
  }
  return frames.map(frame => frame.sort((a, b) => a.level - b.level))
}

// The drawn glow nearest a clicked pixel, if the click is inside its radius.
export function glowAt(spots, toPixel, click, radius) {
  let best = null
  let bestDistance = radius
  for (const spot of spots) {
    const { x, y } = toPixel(spot)
    const distance = Math.hypot(x - click.x, y - click.y)
    if (distance <= bestDistance) { best = spot; bestDistance = distance }
  }
  return best
}

// A glow's risk at the chosen hour next to the risk when the truck passes that point.
export function glowDetails(routes, { routeId, point }, hour) {
  const route = routes.find(r => r.route_id === routeId)
  const spot = route?.heatmap?.points?.[point]
  if (!spot) return null
  const checkpoint = route.checkpoints.reduce((best, c) =>
    Math.abs(c.mile - spot.mile) < Math.abs(best.mile - spot.mile) ? c : best, route.checkpoints[0])
  const index = route.heatmap.hour_offsets.indexOf(hour)
  return {
    route, point, mile: spot.mile, lat: spot.lat, lon: spot.lon,
    level: index < 0 ? null : route.heatmap.risk[point][index],
    time: route.heatmap.hours[index] ?? null,
    checkpoint, passLevel: checkpoint?.risk?.overall?.level ?? null,
  }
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

export function insufficientRoutesError(error) {
  const found = error.details?.found_routes
  const message = error.message + (found === undefined ? '' : ` Found ${found} of 3.`)
  return new PlanValidationError({ message, details: { non_field_errors: [message] } })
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
  const restPlan = restPlanBody(input.restPlan)
  const response = await fetch('/api/routes/plan/', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, signal,
    body: JSON.stringify({
      origin: placeQuery(input.origin), destination: placeQuery(input.destination),
      departure_datetime: instant(input.departure).toISOString(),
      load_weight_lb: Number(input.load), sampling_interval_miles: input.interval,
      rest_breaks: input.restBreaks ?? true,
      ...(restPlan && { rest_plan: restPlan }),
    }),
  })
  const body = await response.json().catch(() => null)
  if (!response.ok || !body?.success || !Array.isArray(body.data?.routes)) {
    const error = body?.error
    if (error?.code === 'insufficient_distinct_routes') throw insufficientRoutesError(error)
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

// Equirectangular segment lengths, scaled by each segment's own latitude.
function segmentLengths(geometry) {
  return geometry.slice(1).map(([lat, lon], i) => {
    const [lat0, lon0] = geometry[i]
    const scale = Math.cos((lat + lat0) / 2 * Math.PI / 180)
    return Math.hypot(lat - lat0, (lon - lon0) * scale)
  })
}

// Where the truck is after `fraction` (0–1) of the route length.
// `westbound` follows the whole trip (origin vs destination), so the truck does not
// flip back and forth on small zigzags of real road geometry.
export function positionAlong(geometry, fraction) {
  if (!geometry?.length) return null
  const westbound = geometry[geometry.length - 1][1] < geometry[0][1]
  const lengths = segmentLengths(geometry)
  const total = lengths.reduce((sum, length) => sum + length, 0)
  let remaining = Math.min(Math.max(fraction, 0), 1) * total
  for (let i = 0; i < lengths.length; i++) {
    const [a, b] = [geometry[i], geometry[i + 1]]
    if (remaining <= lengths[i] || i === lengths.length - 1) {
      const t = lengths[i] ? Math.min(remaining / lengths[i], 1) : 1
      return { lat: a[0] + (b[0] - a[0]) * t, lon: a[1] + (b[1] - a[1]) * t, westbound }
    }
    remaining -= lengths[i]
  }
  const [lat, lon] = geometry[geometry.length - 1]
  return { lat, lon, westbound }
}

// The part of the route between two fractions of its length, following the road.
export function sliceAlong(geometry, from, to) {
  if (!geometry?.length) return []
  const lengths = segmentLengths(geometry)
  const total = lengths.reduce((sum, length) => sum + length, 0)
  const [start, end] = [Math.max(0, Math.min(from, to)), Math.min(1, Math.max(from, to))]
  const points = [positionAlong(geometry, start)]
  let walked = 0
  for (let i = 0; i < lengths.length; i++) {
    walked += lengths[i]
    const at = total ? walked / total : 1
    if (at > start && at < end) points.push({ lat: geometry[i + 1][0], lon: geometry[i + 1][1] })
  }
  points.push(positionAlong(geometry, end))
  return points.map(({ lat, lon }) => [lat, lon])
}

// (seconds since departure, mile) knots from the checkpoint ETAs and rest stops.
// The backend's ETAs already use per-road truck speeds and include the stops, so
// the truck moves between knots and stands still during a stop.
export function tripKnots(route) {
  const points = route.checkpoints ?? []
  if (!points.length) return []
  const start = Date.parse(points[0].eta)
  const at = iso => (Date.parse(iso) - start) / 1000
  const knots = points.map(point => ({ t: at(point.eta), mile: point.mile, stop: null }))
  for (const stop of route.rest_stops ?? []) {
    knots.push({ t: at(stop.starts), mile: stop.mile, stop }, { t: at(stop.ends), mile: stop.mile, stop })
  }
  return knots.sort((a, b) => a.t - b.t || a.mile - b.mile)
}

export function truckAt(route, seconds, knots = tripKnots(route)) {
  const total = route.checkpoints?.at(-1)?.mile ?? 0
  if (!knots.length || seconds <= 0) return { mile: 0, fraction: 0, arrived: false, stop: null }
  const last = knots[knots.length - 1]
  if (seconds >= last.t) return { mile: total, fraction: 1, arrived: true, stop: null }
  const next = knots.findIndex(knot => knot.t > seconds)
  const [a, b] = [knots[next - 1], knots[next]]
  const share = b.t > a.t ? (seconds - a.t) / (b.t - a.t) : 1
  const mile = a.mile + (b.mile - a.mile) * share
  const stop = a.stop && a.stop === b.stop ? a.stop : null
  return { mile, fraction: total > 0 ? mile / total : 1, arrived: false, stop }
}

// Seconds after departure that a forecast hour index stands for.
export function secondsAtHour(route, hour) {
  const hours = route.heatmap?.hours
  const departure = route.checkpoints?.[0]?.eta
  if (!hours?.[hour] || !departure) return hour * 3600
  return (Date.parse(hours[hour]) - Date.parse(departure)) / 1000
}

export function truckProgress(route, hour) {
  const { fraction, arrived } = truckAt(route, secondsAtHour(route, hour))
  return { fraction, arrived }
}

export function roadAt(route, mile) {
  return route.roads?.find(road => road.from_mile <= mile && mile <= road.to_mile)?.road ?? ''
}

export const MAJOR_ROAD_MILES = 5

export function majorRoads(roads = []) {
  return roads.filter(road => road.miles >= MAJOR_ROAD_MILES)
}

export const clock = zoned({ hour: 'numeric', minute: '2-digit' })

export function hoursLabel(hours) {
  return duration(hours * 3600)
}

export function versionLabel(info) {
  if (!info?.version) return ''
  const commit = info.commit && info.commit !== 'unknown' ? ' · ' + info.commit : ''
  return 'v' + info.version + commit
}

// What a driver needs next, at a moment of the trip (seconds after departure).
export function driverView(route, seconds) {
  const state = truckAt(route, seconds)
  const { mile } = state
  const total = route.checkpoints?.at(-1)?.mile ?? 0
  const roads = route.roads ?? []
  const road = roadAt(route, mile)
  const nextRoad = roads.find(r => r.from_mile > mile + 0.05 && r.road !== road) ?? null
  const ahead = (route.checkpoints ?? []).find(point => point.mile > mile + 0.05) ?? null
  const stop = (route.rest_stops ?? []).find(s => s.mile > mile + 0.05 || (state.stop && s === state.stop)) ?? null
  return {
    ...state,
    road,
    nextRoad: nextRoad && { road: nextRoad.road, inMiles: nextRoad.from_mile - mile },
    checkpoint: ahead && { point: ahead, inMiles: ahead.mile - mile },
    stop: state.stop,
    nextStop: state.stop ? null : stop && { stop, inMiles: stop.mile - mile },
    remainingMiles: Math.max(0, total - mile),
    arrival: route.arrival_eta || route.checkpoints?.at(-1)?.eta || null,
  }
}

// Forecast playback: one trip hour every HOUR_STEP_MS at 1x; the speed button cycles faster.
export const HOUR_STEP_MS = 1800
export const PLAYBACK_SPEEDS = [1, 2, 4, 8]
export const hourStepMs = speed => HOUR_STEP_MS / speed
export function nextSpeed(speed) {
  const index = PLAYBACK_SPEEDS.indexOf(speed)
  return index < 0 ? PLAYBACK_SPEEDS[0] : PLAYBACK_SPEEDS[(index + 1) % PLAYBACK_SPEEDS.length]
}
