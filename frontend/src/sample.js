import { levels, localTime } from './planning.js'

// Illustrative trip for exploring the controls without calling the external services.
// Each vertex is a sample checkpoint. Live results always come from the planner.
const start = [39.74, -104.99]
const end = [39.1, -94.58]
const examples = [
  {
    summary: 'I-70 E', distance: 605, minutes: 544, average: 250 / 605,
    high: 0, severe: 0, risk: '00001111000000',
    geometry: [start,[39.74,-104.06],[39.3,-103.18],[39.29,-102.27],[39.34,-101.34],
      [39.02,-100.48],[38.88,-99.57],[38.89,-98.64],[38.87,-97.71],[38.99,-96.81],
      [39.06,-95.9],[39.01,-95.02],[39.1,-94.67],end],
  },
  {
    summary: 'I-76 E · I-80 E', distance: 691, minutes: 620, average: 450 / 691,
    high: 150, severe: 0, risk: '001122100000000',
    geometry: [start,[40.23,-104.19],[40.54,-103.37],[41.08,-102.52],[41.12,-101.55],
      [41.1,-100.6],[40.9,-99.67],[40.69,-98.76],[40.81,-97.81],[40.82,-96.88],
      [40.67,-96.04],[40.12,-95.45],[39.75,-94.88],[39.27,-94.67],end],
  },
  {
    summary: 'US-50 E · I-35 N', distance: 675, minutes: 647, average: 750 / 675,
    high: 150, severe: 100, risk: '000011223210000',
    geometry: [start,[39.09,-104.85],[38.49,-104.61],[38.05,-103.83],[38.07,-102.91],
      [38.05,-101.98],[37.99,-101.05],[37.79,-100.17],[37.91,-99.25],[38.05,-98.35],
      [38.09,-97.43],[38.38,-96.61],[38.56,-95.73],[38.91,-94.86],end],
  },
]
const winds = [14, 29, 39, 48, 57]
export function sampleTrip() {
  const departure = new Date()
  departure.setMinutes(0, 0, 0)
  departure.setHours(departure.getHours() + 2)
  const at = hours => new Date(+departure + hours * 3600000).toISOString()
  const offsets = Array.from({ length: 49 }, (_, i) => i)
  const input = { origin: 'Denver, CO', destination: 'Kansas City, MO', load: '28000',
    departure: localTime(departure), interval: 50 }
  const routes = examples.map((trip, id) => {
    const checkpoints = trip.geometry.map(([lat, lon], index) => {
      const level = Number(trip.risk[index])
      const rainLevel = [0, 0, 1, 2][level]
      const mile = Math.min(index * 50, trip.distance)
      return {
        lat, lon, index, mile, eta: at(mile / trip.distance * trip.minutes / 60),
        risk: {
          overall: { level, label: levels[level] },
          wind: { level, label: levels[level] },
          rain: { level: rainLevel, label: levels[rainLevel] },
          snow: { level: 0, label: levels[0] },
          drivers: level ? ['wind'] : [],
        },
        weather: { wind_mph: winds[level] + index % 3, rain_in_hr: level * 0.09, snow_in_hr: 0 },
      }
    })
    return {
      route_id: id, label: 'Route ' + 'ABC'[id], is_travelable: true, is_recommended: id === 0,
      geometry: trip.geometry, summary: trip.summary, distance_miles: trip.distance,
      arrival_eta: at(trip.minutes / 60), duration_seconds: trip.minutes * 60, average_risk: trip.average,
      segment_miles: { High: trip.high, Severe: trip.severe, Unknown: 0 },
      checkpoints,
      heatmap: {
        points: checkpoints, hours: offsets.map(at), hour_offsets: offsets,
        risk: checkpoints.map(({ risk }, i) => offsets.map(h => h === 0 ? risk.overall.level :
          Math.max(0, Math.round(1 + 1.8 * Math.sin(i / 2 - h / 5) + Math.cos(id + h / 3))))),
      },
    }
  })
  return { input, plan: { routes, sample: true,
    advisory: 'Route A avoids all High and Severe miles and has the shortest travel time.' } }
}
