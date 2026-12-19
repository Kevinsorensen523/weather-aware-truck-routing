// Keeps the trip on screen across a page refresh. sessionStorage lives only as long as
// the tab, so a new tab still opens on the first screen.
const KEY = 'skyhaul.trip'

const hasRoutes = trip => Boolean(trip?.input) && Array.isArray(trip?.plan?.routes) && trip.plan.routes.length > 0

export function saveTrip(trip, storage = globalThis.sessionStorage) {
  if (!hasRoutes(trip)) return
  try {
    storage?.setItem(KEY, JSON.stringify(trip))
  } catch {
    // Full or blocked storage: a refresh simply starts on the first screen.
  }
}

export function loadTrip(storage = globalThis.sessionStorage) {
  try {
    const trip = JSON.parse(storage?.getItem(KEY) ?? 'null')
    return hasRoutes(trip) ? trip : null
  } catch {
    return null
  }
}
