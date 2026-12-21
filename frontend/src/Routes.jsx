import { useEffect, useRef, useState } from 'react'
import RouteComparison from './RouteComparison.jsx'
import { instant } from './timeZone.js'
import { CalendarDays, Check, ChevronRight, Clock3, Copy, Edit3, List, MapPin, Milestone, ShieldCheck, Weight } from 'lucide-react'
import { colors, dateTime, duration, levels, riskSegments, routeColors, unknown } from './planning.js'
import { buildTripLink } from './tripLink.js'
import { placeLabel } from './places.js'
import { Checkpoints } from './Checkpoints.jsx'
import { Alerts, Avoid, Departures, RoadList, Timing, WaitWarning } from './TripDetails.jsx'

function RiskStrip({ route, onPoint }) {
  const [active, setActive] = useState(0)
  const segments = riskSegments(route.checkpoints)
  function move(event, index) {
    const steps = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: segments.length - 1 }
    if (!(event.key in steps)) return
    event.preventDefault()
    event.currentTarget.parentElement.children[steps[event.key]]?.focus()
  }
  return <div className="strip" role="group" aria-label={route.label + ' risks by mile. Use arrow keys to move.'}>
    {segments.map(({ from, to, miles, level, point }, i) => {
      const label = 'Miles ' + from + '–' + to + ' · ' + (levels[level] ?? 'Unknown')
      return <button key={i} style={{ flexGrow: miles, '--level': colors[level] ?? unknown }}
        tabIndex={i === active ? 0 : -1} onFocus={() => setActive(i)}
        aria-label={label} title={label} onKeyDown={e => move(e, i)}
        onClick={() => onPoint(route, point)} />
    })}
  </div>
}

function RouteCard({ route, selected, select, advisory, onPoint, openList, plan, onRoad, road, replan, restPlan, onRestPlan }) {
  const miles = route.segment_miles
  const arrival = route.arrival_eta || route.checkpoints.at(-1).eta
  return <article className={'card' + (selected ? ' selected' : '')} style={{ '--route': routeColors[route.route_id] }}>
    <button className="route-button" aria-pressed={selected} onClick={() => select(route.route_id)}>
      <span className="card-heading">
        <span className="route-key">{route.label.slice(-1)}</span>
        <b>{route.label}</b>
        {route.is_recommended && <span className="badge"><Check />Recommended</span>}
        {route.is_travelable && route.average_risk === null &&
          <span className="badge missing">No weather data</span>}
        {!route.is_travelable && <span className="badge danger">No Travel</span>}
        {route.is_long_detour && <span className="badge detour" title="Longer than the fastest of the three routes">
          +{duration(route.extra_hours_vs_fastest * 3600)}</span>}
        <ChevronRight size={16} />
      </span>
      <span className="journey"><strong>{duration(route.duration_seconds)}</strong>
        <span>{route.distance_miles.toLocaleString('en-US', { maximumFractionDigits: 1 })} mi</span>
        {route.summary && <span title={route.summary}>via {route.summary}</span>}
      </span>
      {selected && <span className="arrival"><Clock3 size={13} /> Arrive {dateTime.format(new Date(arrival))}</span>}
    </button>
    <RiskStrip route={route} onPoint={onPoint} />
    <div className="metrics">
      <span>Severe <b>{miles.Severe} mi</b></span>
      <span>High <b>{miles.High} mi</b></span>
      <span>Avg. risk <b>{route.average_risk == null ? 'Unknown' : route.average_risk.toFixed(2)}</b></span>
    </div>
    {miles.Unknown > 0 && <small>{miles.Unknown} mi with unknown weather</small>}
    {route.is_recommended && <p className="reason"><ShieldCheck size={17} />{advisory}</p>}
    {route.is_recommended && <WaitWarning option={plan.wait_option} replan={replan} />}
    {(route.alerts?.length > 0 || selected) && <Alerts route={route} status={selected ? plan.alerts_status : 'ok'} />}
    {selected && <Avoid route={route} />}
    {selected && <Timing route={route} model={plan.timing_model} restPlan={restPlan} onRestPlan={onRestPlan} />}
    {selected && <RoadList route={route} onRoad={onRoad} active={road} />}
    {selected && <button className="show-list" onClick={openList}>
      <List size={16} />View {route.checkpoints.length} checkpoints<ChevronRight size={15} />
    </button>}
  </article>
}

function stopLabel(place) {
  return placeLabel(place).replace(/, United States$/, '')
}

const COPIED_MS = 2000

export default function Routes({ plan, input, selected, select, onPoint, edit, replan, replanRests, onRoad, road }) {
  const [listing, setListing] = useState(false)
  const [copied, setCopied] = useState(false)
  const [copyFallback, setCopyFallback] = useState('')
  const copyField = useRef(null)
  const copiedTimer = useRef(null)
  useEffect(() => () => clearTimeout(copiedTimer.current), [])
  useEffect(() => {
    if (!copyFallback) return
    copyField.current?.focus()
    copyField.current?.select()
  }, [copyFallback])
  const { routes } = plan
  const chosen = routes.find(route => route.route_id === selected)
  const best = routes.find(route => route.is_recommended)
  return <>
    <section className="trip">
      <div className="trip-actions">
        <button className="edit" onClick={async () => {
          clearTimeout(copiedTimer.current)
          const link = buildTripLink(input, window.location.href)
          try {
            if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable')
            await navigator.clipboard.writeText(link)
            setCopyFallback('')
            setCopied(true)
            copiedTimer.current = setTimeout(() => setCopied(false), COPIED_MS)
          } catch {
            setCopied(false)
            setCopyFallback(link)
          }
        }}><Copy size={14} />{copied ? 'Copied' : 'Copy link'}</button>
        <button className="edit" onClick={edit}><Edit3 size={14} />Edit trip</button>
      </div>
      {copyFallback && <div className="copy-fallback">
        <label htmlFor="share-link-fallback">Copy this link</label>
        <input ref={copyField} id="share-link-fallback" aria-label="Shareable trip link" readOnly
          value={copyFallback} onFocus={event => event.currentTarget.select()} />
      </div>}
      <div className="stops">
        <strong title={placeLabel(input.origin)}><i />{stopLabel(input.origin)}</strong>
        <strong title={placeLabel(input.destination)}><MapPin size={17} />{stopLabel(input.destination)}</strong>
      </div>
      <div className="params">
        <span title="Departure"><CalendarDays />{dateTime.format(instant(input.departure))}</span>
        <span title="Load weight"><Weight />{Number(input.load).toLocaleString('en-US')} lb</span>
        <span title="Sampling interval"><Milestone />{input.interval} mi</span>
        <span title="Hours-of-Service rest stops in the ETAs">{input.restBreaks === false ? 'No rest stops' : 'HOS stops'}
          {input.restPlan?.miles?.length > 0 && ' · ' + input.restPlan.miles.length + ' chosen'}</span>
      </div>
    </section>
    <section className="options">
      <div className="heading"><h2>Route options <span>{routes.length}</span></h2>
        <span className="caption">Risk at arrival</span>
      </div>
      {!best && <p role="alert">{plan.advisory}</p>}
      {routes.map(route => <RouteCard key={route.route_id} route={route}
        selected={route.route_id === selected} select={select} onPoint={onPoint}
        advisory={plan.advisory} openList={() => setListing(true)} plan={plan} onRoad={onRoad} road={road}
        replan={replan} restPlan={input.restPlan ?? null} onRestPlan={replanRests} />)}
      {routes.length > 1 && <RouteComparison plan={plan} selected={selected} select={select} />}
      <Departures plan={plan} replan={replan} />
      {listing && chosen && <Checkpoints route={chosen} close={() => setListing(false)} onPoint={onPoint} />}
    </section>
  </>
}
