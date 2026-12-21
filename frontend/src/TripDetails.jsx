import { useState } from 'react'
import { AlertTriangle, BedDouble, ChevronDown, Clock3, Coffee, Flag, Hourglass, MapPin, OctagonAlert, Route as RouteIcon, Truck, X } from 'lucide-react'
import { colors, duration, hoursLabel, levels, localTime, majorRoads, unknown } from './planning.js'
import { avoidWindows } from './avoid.js'
import { addRest, MAX_RESTS, removeRest, restChoices, tripSchedule } from './schedule.js'
import { zoneFormat } from './timeZone.js'

// Looked up on each call, so times follow the chosen US zone.
export const dayTime = { format: date => zoneFormat({ weekday: 'short', hour: 'numeric', minute: '2-digit' }).format(date) }
const severityRank = { Extreme: 0, Severe: 1, Moderate: 2, Minor: 3 }

function miles(value) {
  return Math.round(value).toLocaleString('en-US')
}

// A collapsed section: one summary line, details on demand. Keeps the panel short.
export function Fold({ icon, title, summary, label, children, open = false }) {
  return <section className="fold" aria-label={label ?? title}>
    <details open={open || undefined}>
      <summary>{icon}<b>{title}</b><span>{summary}</span><ChevronDown size={15} className="fold-arrow" /></summary>
      <div className="fold-body">{children}</div>
    </details>
  </section>
}

function departureSummary(options) {
  const best = options.find(option => option.is_best)
  if (!best) return 'No eligible time up to +24 h'
  return best.offset_hours ? 'Leave +' + best.offset_hours + ' h: safer' : 'Requested time is safest'
}

// Would leaving later be safer? The API re-ranks every route for each offset.
export function Departures({ plan, replan }) {
  const options = plan.departure_options ?? []
  if (!options.length) return null
  return <Fold icon={<Clock3 size={16} />} title="Departure time" summary={departureSummary(options)}>
    <div className="departures">
    <p>{plan.departure_advice}</p>
    <ol>{options.map(option => {
      const level = option.max_risk_level
      return <li key={option.offset_hours} className={option.is_best ? 'best' : ''}>
        <span className="offset">{option.offset_hours ? '+' + option.offset_hours + ' h' : 'Requested'}</span>
        <span className="when">{dayTime.format(new Date(option.departure_datetime))}
          {option.arrival_eta && <> → arrive {dayTime.format(new Date(option.arrival_eta))}</>}</span>
        <span className="level" style={{ '--level': option.is_eligible ? colors[level?.level] ?? unknown : colors[4] }}>
          {option.is_eligible ? 'Max ' + (level?.label ?? 'Unknown') : 'No Travel'}
        </span>
        <span className="detail">{option.label} · Severe {miles(option.severe_miles)} mi · High {miles(option.high_miles)} mi</span>
        {option.is_best && option.offset_hours > 0 && replan &&
          <button onClick={() => replan(localTime(new Date(option.departure_datetime)))}>Plan this</button>}
      </li>
    })}</ol>
    </div>
  </Fold>
}

// Official NWS alerts that are active now. Supplementary: they never change the ranking.
export function Alerts({ route, status }) {
  const alerts = [...(route.alerts ?? [])].sort((a, b) =>
    (severityRank[a.severity] ?? 4) - (severityRank[b.severity] ?? 4))
  if (status === 'unavailable' || status === 'partial') {
    return <p className="alerts-note">
      {status === 'partial' ? 'Some official NWS alerts could not be checked.' : 'Official NWS alerts are unavailable right now.'}
    </p>
  }
  if (!alerts.length) return null
  return <section className="alerts" aria-label={'Official weather alerts on ' + route.label}>
    <h4><AlertTriangle size={15} />Active NWS alerts <small>now · not used for ranking</small></h4>
    <ul>{alerts.map(alert => <li key={alert.id} className={'severity-' + alert.severity.toLowerCase()}>
      <b>{alert.event}</b>
      <span>{alert.from_mile === alert.to_mile ? 'near mile ' + miles(alert.from_mile)
        : 'miles ' + miles(alert.from_mile) + '–' + miles(alert.to_mile)}
        {alert.ends && ' · until ' + dayTime.format(new Date(alert.ends))}</span>
      {alert.area && <small title={alert.area}>{alert.area}</small>}
    </li>)}</ul>
  </section>
}

const AVOID_SHOWN = 6

// Stretches forecast at High or worse in the next 48 h, and when, so a driver can time around them.
export function Avoid({ route }) {
  const windows = avoidWindows(route)
  const onPlan = windows.filter(w => w.onPlan).length
  const summary = !windows.length ? 'Nothing High or worse in the forecast'
    : windows.length + ' stretch' + (windows.length > 1 ? 'es' : '') + (onPlan ? ' · ' + onPlan + ' on this plan' : ' · none on this plan')
  return <Fold icon={<OctagonAlert size={15} />} title="When to avoid" summary={summary} label={'When to avoid on ' + route.label}>
    <div className="avoid">
      {windows.length > 0 && <ol>{windows.slice(0, AVOID_SHOWN).map(w => <li key={w.fromMile + w.start}
        className={w.onPlan ? 'on-plan' : ''} style={{ '--level': colors[w.level] }}>
        <b>{levels[w.level]}</b>
        <span>{w.road ? w.road + ' · ' : ''}{w.fromMile === w.toMile ? 'mile ' + miles(w.fromMile)
          : 'miles ' + miles(w.fromMile) + '–' + miles(w.toMile)}</span>
        <small>{dayTime.format(new Date(w.start))} – {dayTime.format(new Date(w.end))}
          {w.onPlan && <em> · your ETA falls inside</em>}</small>
      </li>)}</ol>}
      {windows.length > AVOID_SHOWN && <small>and {windows.length - AVOID_SHOWN} more later in the forecast</small>}
      <small className="model">From the hourly forecast at the heatmap points; a later or earlier departure can miss them.</small>
    </div>
  </Fold>
}

// Shorter routes are blocked now, but waiting for one still arrives sooner than this detour.
// Shown under the recommendation; it never changes it.
export function WaitWarning({ option, replan }) {
  if (!option) return null
  return <div className="wait-warning" role="note">
    <Hourglass size={17} aria-hidden="true" />
    <p><b>{option.label} could get you there sooner.</b> Wait about {option.wait_hours} h: leave{' '}
      {dayTime.format(new Date(option.departure_datetime))}, arrive {dayTime.format(new Date(option.arrival_eta))},
      about {hoursLabel(option.saves_hours)} earlier, with no more weather risk
      (max {option.max_risk_level?.label ?? 'Unknown'}).</p>
    {replan && <button onClick={() => replan(localTime(new Date(option.departure_datetime)))}>
      Plan leaving +{option.wait_hours} h</button>}
  </div>
}

const stopNames = { rest: '10-h rest', break: '30-min break' }

function ScheduleStop({ leg, onRemove }) {
  return <li className={'stop' + (leg.planned ? ' planned' : '')}>
    {leg.type === 'rest' ? <BedDouble size={14} /> : <Coffee size={14} />}
    <span><b>{stopNames[leg.type]}</b> at mile {miles(leg.fromMile)}{leg.road && ' (' + leg.road + ')'}
      {leg.planned && <em> · your choice</em>}</span>
    <small>{dayTime.format(new Date(leg.from))} → drive again {dayTime.format(new Date(leg.to))}</small>
    {onRemove && <button className="icon" aria-label={'Remove the rest at mile ' + miles(leg.fromMile)}
      onClick={onRemove}><X size={14} /></button>}
  </li>
}

// The day as the driver lives it: depart, drive, stop, drive again, arrive.
function Schedule({ route, onRemove }) {
  const legs = tripSchedule(route)
  if (!legs.length) return null
  return <ol className="schedule">
    <li className="edge"><MapPin size={14} /><span><b>Depart</b></span><small>{dayTime.format(new Date(legs[0].from))}</small></li>
    {legs.map(leg => leg.type === 'drive'
      ? <li key={'d' + leg.from} className="drive"><Truck size={14} />
        <span>Drive {duration(leg.seconds)} · mile {miles(leg.fromMile)}–{miles(leg.toMile)}</span></li>
      : <ScheduleStop key={'s' + leg.from} leg={leg} onRemove={leg.planned && onRemove ? () => onRemove(leg.fromMile) : null} />)}
    <li className="edge"><Flag size={14} /><span><b>Arrive</b></span><small>{dayTime.format(new Date(legs.at(-1).to))}</small></li>
  </ol>
}

// The driver picks a checkpoint for a 10-h rest; the API re-times the trip and re-reads the weather.
function RestPicker({ route, restPlan, onRestPlan }) {
  const choices = restChoices(route)
  const [mile, setMile] = useState('')
  const mine = restPlan?.routeId === route.route_id ? restPlan : null
  if (!choices.length) return null
  const full = (mine?.miles.length ?? 0) >= MAX_RESTS
  const id = 'rest-at-' + route.route_id
  return <div className="rest-picker">
    <label htmlFor={id}>Choose where to rest 10 h</label>
    <div>
      <select id={id} value={mile} onChange={event => setMile(event.target.value)} disabled={full}>
        <option value="">Pick a checkpoint…</option>
        {choices.map(c => <option key={c.mile} value={c.mile} disabled={mine?.miles.includes(c.mile)}>
          Mile {miles(c.mile)}{c.road && ' · ' + c.road} · {dayTime.format(new Date(c.eta))}
          {c.level != null && ' · ' + levels[c.level]}
        </option>)}
      </select>
      <button disabled={mile === '' || full} onClick={() => onRestPlan(addRest(restPlan, route.route_id, Number(mile)))}>
        Rest here</button>
    </div>
    {full && <small>Up to {MAX_RESTS} chosen rests per trip.</small>}
    {restPlan && !mine && <small>Rests chosen on another route are replaced.</small>}
    {mine && <button className="link" onClick={() => onRestPlan(null)}>Use automatic stops only</button>}
    <small className="model">The trip is re-timed and the weather re-read at the new ETAs. Automatic stops
      still apply whenever the 8-h or 11-h driving limit comes first.</small>
  </div>
}

// Where the time goes: driving at truck speed plus Hours-of-Service stops, and when the truck moves again.
export function Timing({ route, model, restPlan, onRestPlan }) {
  const stops = route.rest_stops ?? []
  if (route.driving_hours == null) return null
  const stopHours = Math.max(route.duration_hours - route.driving_hours, 0)
  const summary = hoursLabel(route.driving_hours) + ' driving' + (stops.length
    ? ' + ' + duration(stopHours * 3600) + ' in ' + stops.length + ' stop' + (stops.length > 1 ? 's' : '') : '')
  const remove = onRestPlan ? mile => onRestPlan(removeRest(restPlan, mile)) : null
  // Stays open after the trip is re-timed for a rest chosen on this route.
  const open = restPlan?.routeId === route.route_id
  return <Fold icon={<Coffee size={15} />} title="Schedule" summary={summary} label={route.label + ' schedule'} open={open}>
    <div className="timing">
    <Schedule route={route} onRemove={remove} />
    {onRestPlan && <RestPicker route={route} restPlan={restPlan} onRestPlan={onRestPlan} />}
    <small className="model">ETAs use each road's speed, capped at {model?.truck_max_speed_mph ?? 65} mph for trucks
      {model?.rest_breaks === false ? ', without automatic rest stops' : ', plus FMCSA rest stops (30 min after 8 h, 10 h after 11 h driving)'}.
      Weather is read at the forecast hour nearest each ETA.</small>
    </div>
  </Fold>
}

// The roads the route follows, in order. Choosing one highlights it on the map.
export function RoadList({ route, onRoad, active }) {
  const [all, setAll] = useState(false)
  const roads = route.roads ?? []
  if (!roads.length) return null
  const major = majorRoads(roads)
  const shown = all || !major.length ? roads : major
  const names = (major.length ? major : roads).map(road => road.road)
  const summary = [...new Set(names)].slice(0, 3).join(' · ') + ' · ' + roads.length + ' roads'
  return <Fold icon={<RouteIcon size={15} />} title="Roads" summary={summary} label={'Roads on ' + route.label}>
    <div className="roads">
    <ol>{shown.map(road => {
      const current = active?.routeId === route.route_id && active.from_mile === road.from_mile
      return <li key={road.from_mile + road.road}>
        <button aria-pressed={current} onClick={() => onRoad(current ? null : { routeId: route.route_id, ...road })}>
          <b>{road.road}</b>
          <span>mi {miles(road.from_mile)}–{miles(road.to_mile)}</span>
          <span className="len">{road.miles < 1 ? '<1' : miles(road.miles)} mi</span>
          {road.names.length > 0 && <small>{road.names.join(' · ')}</small>}
        </button>
      </li>
    })}</ol>
    {major.length > 0 && major.length < roads.length && <button className="link" onClick={() => setAll(!all)}>
      {all ? 'Show main roads only' : 'Show all ' + roads.length + ' roads and streets'}
    </button>}
    </div>
  </Fold>
}
