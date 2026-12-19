import { duration } from './planning.js'

const metrics = [
  ['Travel time', route => duration(route.duration_seconds)],
  ['Distance', route => `${route.distance_miles.toFixed(1)} mi`],
  ['No Travel', route => `${route.segment_miles['No Travel'] ?? 0} mi`],
  ['Severe', route => `${route.segment_miles.Severe ?? 0} mi`],
  ['High', route => `${route.segment_miles.High ?? 0} mi`],
  ['Average risk', route => route.average_risk == null ? 'Unknown' : route.average_risk.toFixed(2)],
  ['Unknown weather', route => `${route.segment_miles.Unknown ?? 0} mi`],
]

export default function RouteComparison({ plan, selected, select }) {
  return <details className="route-comparison">
    <summary>Route comparison</summary>
    <div className="comparison-scroll" role="region" aria-label="Route comparison" tabIndex={0}>
      <table>
        <caption>Weather risk at the truck’s arrival</caption>
        <thead><tr><th scope="col">Metric</th>{plan.routes.map(route =>
          <th scope="col" key={route.route_id}>
            <button aria-pressed={selected === route.route_id} onClick={() => select(route.route_id)}>
              {route.label}
            </button>
            {route.is_recommended && <small>Recommended</small>}
          </th>)}
        </tr></thead>
        <tbody>{metrics.map(([label, value]) => <tr key={label}>
          <th scope="row">{label}</th>
          {plan.routes.map(route => <td key={route.route_id}>{value(route)}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
  </details>
}
