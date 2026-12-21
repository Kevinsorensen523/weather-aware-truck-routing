// What changed in each release, newest first, shown from the version badge in the header:
// a one-line summary per release, and its details on click.
// Keep it in step with the README "Versions" table (a test checks the version list).
// Add the entry in the release PR, with the backend/VERSION bump; until the server runs
// that version, the entry stays hidden.

export const changelog = [
  { version: '1.7.0', summary: "Wait-or-detour warning, chosen rest stops and a trip schedule", items: [
    'A warning under the recommended route when waiting a few hours for a shorter route gets you there sooner, with no more weather risk. "Plan leaving +N h" re-plans it.',
    'Routes that take much longer than the fastest one show a gold "+14h"-style badge.',
    'Schedule: depart, drive, each stop with the time you drive again, arrive.',
    'Choose where to take a 10-h rest; the trip is re-timed and the weather re-read.',
    'Departure times list the arrival time too, and this "What\'s new" list.',
  ] },
  { version: '1.6.2', summary: "US time zones, clickable heatmap and \"When to avoid\"", items: [
    'Choose the US time zone in the trip form; it shows its UTC offset.',
    'Click the heatmap: risk at the slider hour next to the risk when the truck passes.',
    '"When to avoid" lists the stretches and hours to stay off on each route.',
  ] },
  { version: '1.6.1', summary: "Share-link and sample heatmap polish", items: [
    'Share links keep long place names tidy, and the copy field gets focus.',
    'The sample heatmap matches the checkpoint the truck is passing.',
  ] },
  { version: '1.6.0', summary: "Rules check, share links and a wider route search", items: [
    'The Risk guide can check each rule of the brief live.',
    'Copy a link to share a trip.',
    'A wider search finds three distinct routes on more trips.',
  ] },
  { version: '1.5.0', summary: "Always three distinct routes; trips survive a refresh", items: [
    'Every plan has three distinct routes, or says why it cannot.',
    'A refresh keeps the trip on screen.',
    'Slower truck playback, with speeds up to 8×.',
  ] },
  { version: '1.4.0', summary: "Weather comparison, hazard alerts and HTTPS", items: [
    'Compare the routes\' weather side by side.',
    'Hazard alerts ahead while following the truck.',
    'The app moved to its own HTTPS address.',
  ] },
  { version: '1.3.2', summary: "Recent places and truck hubs in location fields", items: ['Location fields offer recent places and popular truck hubs before you type.'] },
  { version: '1.3.1', summary: "A shorter, folded route panel", items: [
    'A shorter route panel: cards first, details folded to one line.',
    'A note when fewer than three routes exist.',
  ] },
  { version: '1.3.0', summary: "Follow-truck view and longer forecasts", items: [
    'Follow-truck driver view.',
    'The forecast timeline grows with long trips, up to 120 h.',
  ] },
  { version: '1.2.2', summary: "Opening loader and an honest first screen", items: ['An opening loader, and the first screen asks for your trip instead of showing sample data.'] },
  { version: '1.2.1', summary: "Legend for break and rest pills", items: ['The map legend explains the 30m break and 10h rest pills.'] },
  { version: '1.2.0', summary: "Truck ETAs, rest stops, roads and NWS alerts", items: [
    'ETAs at truck speed with FMCSA rest stops.',
    'Road list with map highlight, departure-time advice and official NWS alerts.',
    'The driven road turns grey; the version shows in the header.',
  ] },
  { version: '1.1.0', summary: "Docker, outage handling, gusts and a new look", items: ['Docker setup, clearer outage messages, wind gusts, a real-road sample, app icon and truck marker.'] },
  { version: '1.0.0', summary: "First release: weather-aware route planner", items: ['Route planner with weather risk at each arrival time, route ranking, forecast heatmap and place search.'] },
]

export function compareVersions(a, b) {
  const pa = String(a).split('.').map(Number)
  const pb = String(b).split('.').map(Number)
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const diff = (pa[i] ?? 0) - (pb[i] ?? 0)
    if (diff) return diff
  }
  return 0
}

// Releases up to the running version; with no known version, all of them.
export function releasesUpTo(releases, version) {
  return version ? releases.filter(release => compareVersions(release.version, version) <= 0) : releases
}

export function hasUnseen(latest, seen) {
  return Boolean(latest) && latest !== seen
}

const SEEN_KEY = 'skyhaul.seenVersion'

export function seenVersion(storage = globalThis.localStorage) {
  try { return storage?.getItem(SEEN_KEY) ?? null } catch { return null }
}

export function markSeen(version, storage = globalThis.localStorage) {
  try { storage?.setItem(SEEN_KEY, version) } catch { /* blocked storage: the dot just stays */ }
}
