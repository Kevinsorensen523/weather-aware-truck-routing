// The trip as a driver reads it (drive, stop, drive again, arrive) and the 10-h rests
// the driver chooses. A chosen rest is sent to the API, which re-times the trip and
// re-reads the weather at the new ETAs.

export const MAX_RESTS = 4
const MS = 1000

const seconds = (from, to) => (Date.parse(to) - Date.parse(from)) / MS

function driveLeg(from, to, fromMile, toMile) {
  return { type: 'drive', from, to, fromMile, toMile, seconds: seconds(from, to) }
}

// Driving legs between the rest stops, then the last leg to arrival.
export function tripSchedule(route) {
  const points = route.checkpoints ?? []
  if (!points.length) return []
  const arrival = route.arrival_eta || points.at(-1).eta
  const stops = [...(route.rest_stops ?? [])].sort((a, b) => Date.parse(a.starts) - Date.parse(b.starts))
  const legs = []
  let time = points[0].eta
  let mile = points[0].mile
  for (const stop of stops) {
    legs.push(driveLeg(time, stop.starts, mile, stop.mile))
    legs.push({
      type: stop.kind, from: stop.starts, to: stop.ends, fromMile: stop.mile, toMile: stop.mile,
      seconds: seconds(stop.starts, stop.ends), road: stop.road, planned: Boolean(stop.planned),
    })
    time = stop.ends
    mile = stop.mile
  }
  legs.push(driveLeg(time, arrival, mile, points.at(-1).mile))
  return legs
}

// Where a rest can be chosen: every checkpoint between the origin and the destination.
export function restChoices(route) {
  return (route.checkpoints ?? []).slice(1, -1).map(point => ({
    mile: point.mile, road: point.road, eta: point.eta, level: point.risk?.overall?.level ?? null,
  }))
}

export function addRest(plan, routeId, mile) {
  const miles = plan?.routeId === routeId ? plan.miles : []
  if (miles.includes(mile) || miles.length >= MAX_RESTS) return plan
  return { routeId, miles: [...miles, mile].sort((a, b) => a - b) }
}

export function removeRest(plan, mile) {
  const miles = (plan?.miles ?? []).filter(m => m !== mile)
  return miles.length ? { ...plan, miles } : null
}

export function restPlanBody(plan) {
  return plan?.miles?.length ? { route_id: plan.routeId, rest_miles: plan.miles } : null
}
