export const levels = ['Low', 'Moderate', 'High', 'Severe', 'No Travel']
export const colors = ['#12a477', '#e7b123', '#f57b20', '#e33f50', '#812166']
export const routeColors = ['#1662db', '#8751ce', '#137f93']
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

export async function planTrip(input, signal) {
  const response = await fetch('/api/routes/plan/', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, signal,
    body: JSON.stringify({
      origin: input.origin.trim(), destination: input.destination.trim(),
      departure_datetime: new Date(input.departure).toISOString(),
      load_weight_lb: Number(input.load), sampling_interval_miles: input.interval,
    }),
  })
  const body = await response.json().catch(() => null)
  if (!response.ok || !body?.success || !Array.isArray(body.data?.routes)) {
    const error = body?.error
    if (error?.code === 'validation_error') {
      throw new Error(Object.values(error.details).flat().join(' ') || error.message)
    }
    throw new Error(error?.message || 'The route service is unavailable. Please try again.')
  }
  return body.data
}
