import { CircleDot, Coffee, CornerUpRight, Flag, Navigation, X } from 'lucide-react'
import { colors, dateTime, driverView, levels, secondsAtHour, unknown } from './planning.js'

const miles = value => Math.max(0, Math.round(value)) + ' mi'

function Row({ icon, label, children }) {
  return <li>{icon}<span><small>{label}</small>{children}</span></li>
}

function Now({ view }) {
  if (view.arrived) return 'Arrived'
  if (view.stop) {
    return (view.stop.kind === 'rest' ? '10-h rest' : '30-min break') + ' until '
      + dateTime.format(new Date(view.stop.ends))
  }
  return (view.road || 'Unnamed road') + ' · mile ' + Math.round(view.mile)
}

function Checkpoint({ ahead }) {
  const { point, inMiles } = ahead
  const level = point.risk?.overall?.level
  const wind = point.weather?.wind_mph
  return <>
    <i className="dot" style={{ background: colors[level] ?? unknown }} />
    {levels[level] ?? 'Unknown'} in {miles(inMiles)}
    {wind != null && <> · {Math.round(wind)} mph wind</>}
    <em>ETA {dateTime.format(new Date(point.eta))}</em>
  </>
}

/** Navigation-style summary of the selected route at the forecast hour (simulated, not GPS). */
export default function DriverPanel({ route, hour, onClose }) {
  const view = driverView(route, secondsAtHour(route, hour))
  return <section className="driver glass" aria-label="Driver view" aria-live="polite">
    <div className="driver-head">
      <Navigation size={15} aria-hidden="true" /><b>{route.label}</b><span>+{hour}h</span>
      <button className="icon" aria-label="Stop following the truck" onClick={onClose}><X size={15} /></button>
    </div>
    <p className="driver-now"><Now view={view} /></p>
    {!view.arrived && <ul>
      {view.nextRoad && <Row icon={<CornerUpRight size={15} />} label="Next road">
        {view.nextRoad.road} in {miles(view.nextRoad.inMiles)}</Row>}
      {view.checkpoint && <Row icon={<CircleDot size={15} />} label="Next checkpoint">
        <Checkpoint ahead={view.checkpoint} /></Row>}
      {view.nextStop && <Row icon={<Coffee size={15} />} label="Next stop">
        {view.nextStop.stop.kind === 'rest' ? '10-h rest' : '30-min break'} in {miles(view.nextStop.inMiles)}</Row>}
      <Row icon={<Flag size={15} />} label="Destination">
        {miles(view.remainingMiles)} left{view.arrival && <> · arrive {dateTime.format(new Date(view.arrival))}</>}
      </Row>
    </ul>}
    <small className="driver-note">Simulated from the plan's ETAs, not live GPS.</small>
  </section>
}
