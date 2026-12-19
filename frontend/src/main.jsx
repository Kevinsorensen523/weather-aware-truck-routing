import { useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowDownUp, BadgeCheck, CircleDot, CircleHelp, Clock3, FlaskConical,
  LoaderCircle, MapPin, Route, ShieldCheck, Truck, Weight, X,
} from 'lucide-react'
import 'leaflet/dist/leaflet.css'
import './style.css'
import TripMap from './TripMap.jsx'
import { colors, duration, levels, planTrip, routeColors } from './planning.js'
import { sampleTrip } from './sample.js'

function RiskGuide() {
  const dialog = useRef(null)
  const bands = [
    ['<25', '<0.10', '<0.5'], ['25 to <35', '0.10 to <0.25', '0.5 to <1'],
    ['35 to <45', '0.25 to <0.50', '1 to <2'], ['45 to <55', '0.50 to 1', '2 to 3'],
    ['≥55', '>1', '>3'],
  ]
  return <>
    <button onClick={() => dialog.current.showModal()}><CircleHelp size={17} /> Risk guide</button>
    <dialog ref={dialog} aria-labelledby="guide-title">
      <button aria-label="Close guide" onClick={() => dialog.current.close()}><X /></button>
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
    </dialog>
  </>
}

function TripForm({ input, setInput, busy, reset, submit, error }) {
  const field = name => ({ value: input[name], onChange: e => setInput({ ...input, [name]: e.target.value }) })
  return <form onSubmit={submit}>
    <div className="section-title">
      <h1>Trip details</h1>
      <button type="button" className="text-link" onClick={reset}>Clear</button>
    </div>
    <fieldset disabled={busy}>
      <div className="locations">
        <label>Origin
          <span className="field"><CircleDot className="origin" />
            <input {...field('origin')} placeholder="City, state or coordinates" maxLength={200} required />
          </span>
        </label>
        <button type="button" className="swap" aria-label="Swap origin and destination"
          onClick={() => setInput({ ...input, destination: input.origin, origin: input.destination })}>
          <ArrowDownUp size={16} />
        </button>
        <label>Destination
          <span className="field"><MapPin className="destination" />
            <input {...field('destination')} placeholder="City, state or coordinates" maxLength={200} required />
          </span>
        </label>
      </div>
      <label>Departure <small>Local time</small>
        <span className="field"><input type="datetime-local" {...field('departure')} required /></span>
      </label>
      <label>Load weight
        <span className="field"><Weight /><input type="number" {...field('load')} min="0" max="80000"
          step="any" required placeholder="0–80,000" /><span>lb</span></span>
      </label>
      <div>
        <span className="label">Sampling interval</span>
        <div className="interval" role="group" aria-label="Sampling interval">
          {[10, 25, 50].map(interval => <button key={interval} type="button"
            aria-pressed={input.interval === interval} onClick={() => setInput({ ...input, interval })}>
            {interval} mi
          </button>)}
        </div>
      </div>
      <button className="submit" type="submit">
        {busy ? <><LoaderCircle className="spin" /> Checking weather…</> : <><Route /> Compare routes</>}
      </button>
    </fieldset>
    {error && <p className="alert" role="alert">{error}</p>}
  </form>
}

function Results({ plan, selected, onSelect, busy, error }) {
  const { routes } = plan
  if (!routes.length) return <section className="empty" role="status">
    <Route size={30} />
    <h2>{busy ? 'Planning your trip…' : error ? 'Trip could not be planned' :
      plan.request ? 'No routes found' : 'Ready to plan a trip'}</h2>
    <p>{busy ? 'Looking up routes and weather at each checkpoint.' :
      'Enter two different locations and compare routes to see the results here.'}</p>
  </section>
  const best = routes.find(r => r.is_recommended)
  return <section className="results">
    <div className="section-title">
      <h2>Route comparison</h2>
      <span className="count">{routes.length}</span>
      {plan.sample && <span className="sample"><FlaskConical size={14} /> Sample data</span>}
      <span className="note">Checkpoint risk is based on arrival time</span>
    </div>
    <div className="cards">
      {routes.map(route => {
        const id = route.route_id
        const miles = route.segment_miles
        return <button className="card" key={id} style={{ '--route': routeColors[id] }}
          onClick={() => onSelect(id)} aria-pressed={selected === id}>
          <span className="card-heading">
            <i className={route.is_recommended ? 'solid' : ''} />
            <strong>{route.label}</strong>
            {route.is_recommended && <span className="badge"><BadgeCheck size={15} /> Recommended</span>}
            {!route.is_travelable && <span className="badge danger">{miles['No Travel'] ? 'No Travel' : 'Unavailable'}</span>}
          </span>
          <span className="travel"><Clock3 size={16} />{duration(route.duration_seconds)}
            <b>·</b> {route.distance_miles.toLocaleString('en-US', { maximumFractionDigits: 1 })} mi
            {route.summary && <span title={route.summary}>via {route.summary}</span>}
          </span>
          <span className="metrics">
            <span>Severe<strong>{miles.Severe} mi</strong></span>
            <span>High<strong>{miles.High} mi</strong></span>
            <span>Avg. risk<strong>{route.average_risk == null ? 'Unknown' : route.average_risk.toFixed(2)}</strong></span>
          </span>
          {miles.Unknown > 0 && <small>{miles.Unknown} mi with unknown weather</small>}
        </button>
      })}
    </div>
    <div className={'advisory' + (best ? '' : ' alert')} role="status">
      <ShieldCheck size={19} />{plan.advisory}
      {routes.length < 3 && ' Only ' + routes.length + (routes.length === 1 ? ' route was' : ' routes were') + ' available.'}
    </div>
  </section>
}

function App() {
  const [initial] = useState(sampleTrip)
  const [input, setInput] = useState(initial.input)
  const [plan, setPlan] = useState(initial.plan)
  const [selected, setSelected] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const request = useRef(null)
  const [planId, setPlanId] = useState(0)

  function show(next) {
    setPlan(next)
    setPlanId(id => id + 1)
    setSelected(next.routes[0]?.route_id)
  }

  function reset(sample) {
    request.current?.abort()
    setBusy(false)
    setError('')
    const next = sampleTrip()
    setInput(sample ? next.input : { ...next.input, origin: '', destination: '', load: '', interval: 25 })
    show(sample ? next.plan : { routes: [] })
  }

  async function submit(event) {
    event.preventDefault()
    const controller = new AbortController()
    request.current = controller
    const timeout = setTimeout(() => controller.abort('timeout'), 90000)
    setError('')
    setBusy(true)
    show({ routes: [] })
    try {
      const result = await planTrip(input, controller.signal)
      if (!controller.signal.aborted) show(result)
    } catch (error) {
      if (controller.signal.reason === 'timeout') setError('Planning timed out. Try a wider sampling interval.')
      else if (!controller.signal.aborted) setError(error instanceof TypeError
        ? 'Cannot reach the route service. Check your connection and try again.' : error.message)
    } finally {
      clearTimeout(timeout)
      if (request.current === controller) setBusy(false)
    }
  }

  return <>
    <header>
      <div className="brand"><span><Truck size={24} /></span>Skyhaul</div>
      <span className="subtitle">Weather-aware truck routing</span>
      <nav>
        <button className={plan.sample ? "showing-sample" : ""} onClick={() => reset(true)}><FlaskConical size={16} />{plan.sample ? 'Sample trip' : 'Load sample'}</button>
        <RiskGuide />
      </nav>
    </header>
    <main>
      <div className="workspace">
        <TripForm {...{ input, setInput, busy, submit, error }} reset={() => reset(false)} />
        <TripMap routes={plan.routes} selected={selected} onSelect={setSelected} planId={planId} />
      </div>
      <Results {...{ plan, selected, busy, error }} onSelect={setSelected} />
      <footer>For trip planning only. Routes use a driving profile and do not account for truck restrictions.</footer>
    </main>
  </>
}

createRoot(document.getElementById('root')).render(<App />)
