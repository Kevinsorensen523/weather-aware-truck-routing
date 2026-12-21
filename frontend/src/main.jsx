import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ChevronDown, CircleHelp, CloudOff, FlaskConical, Moon, Plus, RotateCw, Route, Sun, X } from 'lucide-react'
import 'leaflet/dist/leaflet.css'
import './style.css'
import TripMap from './TripMap.jsx'
import TripForm from './TripForm.jsx'
import Routes from './Routes.jsx'
import AppVersion from './AppVersion.jsx'
import { colors, levels, planTrip, PlanServiceError, PlanValidationError } from './planning.js'
import { parseTripLink, withoutTripLink } from './tripLink.js'
import { stopName } from './places.js'
import { sampleTrip } from './sample.js'
import { loadTrip, saveTrip } from './session.js'
import RulesCheck from './RulesCheck.jsx'
import { getTimeZone, instant, loadTimeZone, saveTimeZone, setTimeZone, wallTime } from './timeZone.js'
import logo from '../truck.svg'

function RiskGuide() {
  const dialog = useRef(null)
  const bands = [
    ['<25', '<0.10', '<0.5'], ['25 to <35', '0.10 to <0.25', '0.5 to <1'],
    ['35 to <45', '0.25 to <0.50', '1 to <2'], ['45 to <55', '0.50 to 1', '2 to 3'],
    ['≥55', '>1', '>3'],
  ]
  return <>
    <button aria-label="Risk guide" onClick={() => dialog.current.showModal()}><CircleHelp size={17} /><span>Risk guide</span></button>
    <dialog ref={dialog} aria-labelledby="guide-title">
      <button className="icon" aria-label="Close guide" onClick={() => dialog.current.close()}><X /></button>
      <h2 id="guide-title">Weather risk guide</h2>
      <p>Each checkpoint takes the highest risk at arrival. Gray means weather is unavailable.</p>
      <table>
        <thead><tr><th>Risk</th><th>Wind<br />mph</th><th>Rain<br />in/hr</th><th>Snow<br />in/hr</th></tr></thead>
        <tbody>{bands.map((row, i) => <tr key={i}>
          <th><i style={{ background: colors[i] }} />{levels[i]}</th>
          {row.map((value, j) => <td key={j}>{value}</td>)}
        </tr>)}</tbody>
      </table>
      <p>Above 30,000 lb, winds from 45 to under 55 mph mean No Travel. Above 40,000 lb, winds from 35 to under 45 mph mean Severe.</p>
      <p>Average risk uses a 0–4 scale weighted by miles with known weather. Route ranking compares Severe miles, High miles, average risk, then travel time.</p>
      <p>The heatmap starts at the departure hour. Scrubbing changes the overlay only. Checkpoints and rankings stay tied to the original trip.</p>
      <p>Routes use a driving profile and do not account for truck restrictions.</p>
      <RulesCheck />
    </dialog>
  </>
}

const empty = { routes: [] }
// The first screen invites a real trip; the sample only loads when asked for.
const welcome = () => ({ input: sampleTrip().input, plan: { routes: [], welcome: true } })
// After a refresh, reopen the trip that was on screen.
const firstTrip = () => loadTrip() ?? welcome()

function Welcome({ plan, sample }) {
  return <section className="empty welcome" aria-labelledby="welcome-title">
    <h2 id="welcome-title">Plan a weather-aware truck trip</h2>
    <p>Enter an origin, a destination, a departure time and the load. Skyhaul compares three
      distinct routes using the live forecast at the hour the truck reaches each point.</p>
    <button className="primary" onClick={plan}><Plus size={16} />Plan a trip</button>
    <button onClick={sample}><FlaskConical size={16} />View sample trip</button>
    <small>The sample uses illustrative weather, not a live forecast.</small>
  </section>
}

// Before the first render, so a restored trip's departure reads in the saved zone.
loadTimeZone()

// The same moment as a datetime-local value in another zone; blank or invalid values stay as they are.
function inZone(value, from, to) {
  const moment = instant(value, from)
  return Number.isNaN(moment.getTime()) ? value : wallTime(moment, to)
}

function SampleNotice({ plan }) {
  return <p className="sample-note" role="note">
    <FlaskConical size={15} aria-hidden="true" />
    <span><b>Sample trip.</b> Illustrative weather, not a live forecast.</span>
    <button onClick={plan}>Plan a real trip</button>
  </p>
}

const SPLASH_MIN_MS = 600
const SPLASH_FADE_MS = 400

/** Fade out the static loader from index.html once the app has mounted. */
function useSplash() {
  useEffect(() => {
    const splash = document.getElementById('splash')
    if (!splash) return
    // Keep it up briefly on fast loads so it reads as a loader, not a flicker.
    const wait = Math.max(0, SPLASH_MIN_MS - performance.now())
    const fade = setTimeout(() => splash.classList.add('done'), wait)
    const drop = setTimeout(() => splash.remove(), wait + SPLASH_FADE_MS)
    return () => { clearTimeout(fade); clearTimeout(drop) }
  }, [])
}

function App() {
  const [trip, setTrip] = useState(firstTrip)
  useEffect(() => saveTrip(trip), [trip])
  useSplash()
  const [draft, setDraft] = useState(null)
  const [selected, setSelected] = useState(() => trip.plan.routes[0]?.route_id ?? 0)
  const [focus, setFocus] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  // Inputs of a plan that failed for a temporary reason, kept for "Try again".
  const [retry, setRetry] = useState(null)
  const outage = useRef(null)
  // Move focus to the outage panel so keyboard users are not left on <body>.
  useEffect(() => { if (retry) outage.current?.focus() }, [retry])
  const [light, setLight] = useState(false)
  const [zone, setZone] = useState(getTimeZone)
  // A new zone keeps the shown trip's departure moment; only how it reads changes.
  function changeZone(next) {
    const from = getTimeZone()
    if (!setTimeZone(next)) return
    saveTimeZone(next)
    setTrip(current => ({ ...current, input: { ...current.input, departure: inZone(current.input.departure, from, next) } }))
    setZone(next)
  }
  const [expanded, setExpanded] = useState(true)
  const request = useRef(null)
  const [planId, setPlanId] = useState(0)
  const { input, plan } = trip
  const names = useMemo(() => [stopName(input.origin, 'Origin'), stopName(input.destination, 'Destination')], [input])
  const close = useCallback(() => setFocus(null), [])
  const [road, setRoad] = useState(null)
  const select = useCallback(id => { setSelected(id); setFocus(null); setRoad(null) }, [])
  const openPoint = useCallback((route, point, center = false) => {
    setSelected(route.route_id)
    setFocus({ route, point, center })
    if (center && matchMedia('(max-width: 760px)').matches) window.scrollTo({ top: 0 })
  }, [])

  // `keep` reselects that route when the new plan still has it (e.g. after choosing a rest on it).
  function show(next, keep = null) {
    setTrip(next)
    setPlanId(id => id + 1)
    select(next.plan.routes.find(route => route.route_id === keep)?.route_id ?? next.plan.routes[0]?.route_id)
    setExpanded(true)
  }

  function loadSample() {
    request.current?.abort()
    setBusy(false)
    setError('')
    setRetry(null)
    setDraft(null)
    show(sampleTrip())
  }

  function edit(newTrip) {
    const defaults = sampleTrip().input
    setDraft(newTrip ? { ...defaults, origin: '', destination: '', load: '', interval: 25 } : input)
    setError('')
    setRetry(null)
    close()
  }

  async function submit(values, keep = null) {
    const controller = new AbortController()
    request.current = controller
    const timeout = setTimeout(() => controller.abort('timeout'), 90000)
    setDraft(null)
    setBusy(true)
    setError('')
    setRetry(null)
    show({ input: values, plan: empty })
    try {
      const result = await planTrip(values, controller.signal)
      if (!controller.signal.aborted) show({ input: values, plan: result }, keep)
    } catch (failure) {
      if (request.current !== controller) return
      if (controller.signal.aborted && controller.signal.reason !== 'timeout') return
      const temporary = failure instanceof PlanServiceError ? failure
        : controller.signal.reason === 'timeout' ? new PlanServiceError('timeout')
        : failure instanceof TypeError ? new PlanServiceError('network') : null
      if (temporary) {
        // Nothing is wrong with the trip: keep it and offer a retry instead of the form.
        setRetry(values)
        setError(temporary)
        return
      }
      setDraft(values)
      setError(failure instanceof PlanValidationError ? failure : failure.message)
    } finally {
      clearTimeout(timeout)
      if (request.current === controller) setBusy(false)
    }
  }

  useEffect(() => {
    const shared = parseTripLink(window.location.href)
    if (!shared.hasTripLink) return
    window.history.replaceState(null, '', withoutTripLink(window.location.href))
    if (Object.keys(shared.errors).length) {
      setDraft(shared.input)
      setError({ fields: shared.errors, general: '' })
    } else {
      submit(shared.input)
    }
  }, [])

  return <div className="app" data-theme={light ? 'light' : 'dark'}>
    <header>
      <div className="brand"><img src={logo} alt="" />Skyhaul<AppVersion /></div>
      <h1><Route size={17} />Route planner</h1>
      <nav>
        <button className={plan.sample ? 'demo' : ''} onClick={loadSample}>
          <FlaskConical size={16} />{plan.sample ? 'Sample data' : 'Load sample'}
        </button>
        <RiskGuide />
        <button className="icon" aria-label={light ? 'Dark mode' : 'Light mode'} onClick={() => setLight(!light)}>
          {light ? <Moon /> : <Sun />}
        </button>
        <button className="primary" disabled={busy} onClick={() => edit(true)}><Plus />New trip</button>
      </nav>
    </header>
    <main>
      <aside>
        <button className="sheet-toggle" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          Trip details <ChevronDown size={18} />
        </button>
        <div className="drawer">
          {plan.sample && <SampleNotice plan={() => edit(true)} />}
          {plan.welcome ? <Welcome plan={() => edit(true)} sample={loadSample} />
          : plan.routes.length > 0 ? <Routes key={planId} {...{ plan, input, selected, select, road }}
            onRoad={setRoad} replan={plan.sample ? null : departure => submit({ ...input, departure }, selected)}
            replanRests={plan.sample ? null : restPlan => submit({ ...input, restPlan }, restPlan?.routeId ?? selected)}
            onPoint={(route, point) => openPoint(route, point, true)} edit={() => edit(false)} />
            : <section className="empty" role="status">
              <h2>{busy ? 'Planning your trip…' : retry ? 'Service temporarily unavailable'
                : error ? 'Trip could not be planned' : 'No routes found'}</h2>
              {busy ? <><p>Checking weather at each arrival time.</p><div className="skeleton" />
                <div className="skeleton" /><button onClick={loadSample}>Cancel and load sample</button></> :
                retry ? <div className="outage" ref={outage} tabIndex={-1}>
                  <CloudOff size={28} aria-hidden="true" />
                  <p>{error.message}</p>
                  <p className="trip-kept">{names[0]} → {names[1]}</p>
                  {error.kind === 'timeout' ? <>
                    <button className="primary" onClick={() => edit(false)}>Edit trip</button>
                    <button onClick={() => submit(retry)}><RotateCw size={16} />Try again</button>
                  </> : <>
                    <button className="primary" onClick={() => submit(retry)}><RotateCw size={16} />Try again</button>
                    <button onClick={() => edit(false)}>Edit trip</button>
                  </>}
                  <button onClick={loadSample}><FlaskConical size={16} />View sample trip</button>
                </div> :
                <><p>{error.message || error || 'Try another departure or destination.'}</p>
                  <button className="primary" onClick={() => edit(false)}>Edit trip</button></>}
            </section>}
        </div>
      </aside>
      <TripMap routes={plan.routes} {...{ selected, select, names, focus, close, planId, zone }} highlight={road} onPoint={openPoint} />
    </main>
    {draft && <TripForm initial={draft} error={error} onClose={() => setDraft(null)} onSubmit={values => submit({ ...values, restPlan: null })} zone={zone} onZone={changeZone} />}
  </div>
}

createRoot(document.getElementById('root')).render(<App />)
