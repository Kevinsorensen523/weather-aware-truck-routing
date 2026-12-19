// "When to avoid": stretches of a route that the forecast puts at High or worse, and when.
import { roadAt } from './planning.js'

const HIGH = 2
const HOUR_MS = 3600000

// Runs of consecutive hours at High or worse at one heatmap point.
function runs(row) {
  const found = []
  row.forEach((level, hour) => {
    if (level == null || level < HIGH) return
    const last = found.at(-1)
    if (last && last.end === hour - 1) found[found.length - 1] = { ...last, end: hour, level: Math.max(last.level, level) }
    else found.push({ start: hour, end: hour, level })
  })
  return found
}

const overlaps = (a, b) => a.start <= b.end && b.start <= a.end

// Joins a point's runs with the windows of the point before it when their hours overlap.
function merge(windows, point, pointRuns) {
  const open = windows.filter(w => w.to === point - 1)
  const result = windows.filter(w => w.to !== point - 1)
  const used = new Set()
  for (const run of pointRuns) {
    const match = open.find(w => !used.has(w) && overlaps(w, run))
    if (match) {
      used.add(match)
      result.push({ ...match, to: point, start: Math.min(match.start, run.start), end: Math.max(match.end, run.end),
        level: Math.max(match.level, run.level) })
    } else result.push({ from: point, to: point, ...run })
  }
  return [...result, ...open.filter(w => !used.has(w))]
}

function nearestCheckpoint(checkpoints, mile) {
  return checkpoints.reduce((best, c) => Math.abs(c.mile - mile) < Math.abs(best.mile - mile) ? c : best)
}

// True when the truck reaches a point of the window during one of its risky hours.
function onPlan(route, window) {
  const { points, risk, hours } = route.heatmap
  const first = Date.parse(hours[0])
  for (let point = window.from; point <= window.to; point += 1) {
    const eta = Date.parse(nearestCheckpoint(route.checkpoints, points[point].mile).eta)
    const hour = Math.round((eta - first) / HOUR_MS)
    if ((risk[point][hour] ?? -1) >= HIGH) return true
  }
  return false
}

// The hour a window ends: the start of the hour after its last risky one.
function hourAt(heatmap, index) {
  return heatmap.hours[index] ?? new Date(Date.parse(heatmap.hours.at(-1)) + HOUR_MS).toISOString()
}

// One heatmap point's own High or worse hours, for the map popup.
export function pointWindows(route, point) {
  const { heatmap } = route
  return runs(heatmap.risk[point] ?? []).map(run =>
    ({ level: run.level, start: heatmap.hours[run.start], end: hourAt(heatmap, run.end + 1) }))
}

export function avoidWindows(route) {
  const heatmap = route?.heatmap
  if (!heatmap?.points?.length || !route.checkpoints?.length) return []
  const windows = heatmap.risk.reduce((found, row, point) => merge(found, point, runs(row)), [])
  return windows
    .map(w => ({
      fromMile: heatmap.points[w.from].mile, toMile: heatmap.points[w.to].mile,
      road: roadAt(route, heatmap.points[w.from].mile), level: w.level,
      start: heatmap.hours[w.start], end: hourAt(heatmap, w.end + 1), onPlan: onPlan(route, w),
    }))
    .sort((a, b) => Date.parse(a.start) - Date.parse(b.start) || a.fromMile - b.fromMile)
}
