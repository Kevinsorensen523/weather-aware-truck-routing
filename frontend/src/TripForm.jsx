import { useEffect, useRef, useState } from 'react'
import { ArrowDownUp, ArrowRight, Weight, X } from 'lucide-react'
import PlaceField from './PlaceField.jsx'
import { departureWindow } from './planning.js'
import { TIME_ZONES, getTimeZone, instant, zoneLabel } from './timeZone.js'

// The zone and UTC offset the picker works in, at the chosen moment (daylight saving).
function departureZone(departure) {
  const moment = instant(departure)
  return 'US ' + zoneLabel(getTimeZone(), Number.isNaN(moment.getTime()) ? new Date() : moment)
}

export default function TripForm({ initial, onSubmit, onClose, error, zone, onZone }) {
  const dialog = useRef(null)
  const feedback = useRef(null)
  const [input, setInput] = useState(initial)
  const [bounds, setBounds] = useState(() => departureWindow(new Date()))
  const [issues, setIssues] = useState(error.fields ?? {})
  const [general, setGeneral] = useState(error.general ?? error)
  function update(key, value) {
    setInput(prev => ({ ...prev, [key]: value }))
    setIssues(prev => ({ ...prev, [key]: undefined }))
    setGeneral('')
  }
  function validation(key, label) {
    return {
      onInvalid: event => {
        const message = label + ': ' + event.currentTarget.validationMessage
        setIssues(prev => ({ ...prev, [key]: message }))
      },
      'aria-invalid': !!issues[key],
      'aria-describedby': issues[key] ? key + '-error' : undefined,
    }
  }
  function message(key) {
    return issues[key] && <small className="field-error" id={key + '-error'}>{issues[key]}</small>
  }
  useEffect(() => {
    dialog.current.showModal()
    if (error.general) feedback.current?.focus()
    else dialog.current.querySelector('[aria-invalid=true]')?.focus()
    const timer = setInterval(() => setBounds(departureWindow(new Date())), 60000)
    return () => clearInterval(timer)
  }, [])

  return <dialog ref={dialog} onCancel={onClose} aria-labelledby="trip-heading">
    <form onSubmit={event => { event.preventDefault(); onSubmit(input) }}>
      <div className="heading">
        <h2 id="trip-heading">Plan a trip</h2>
        <button type="button" className="icon" aria-label="Close planner" onClick={onClose}><X /></button>
      </div>
      <div className="places">
        <PlaceField name="Origin" error={issues.origin} value={input.origin} onChange={value => update('origin', value)} />
        <button className="swap icon" aria-label="Swap origin and destination" type="button"
          onClick={() => { update('origin', input.destination); update('destination', input.origin) }}>
          <ArrowDownUp />
        </button>
        <PlaceField name="Destination" error={issues.destination} value={input.destination} onChange={value => update('destination', value)} />
      </div>
      <label>Departure
        <span className="field">
          <input type="datetime-local" {...validation('departure', 'Departure')} value={input.departure} {...bounds}
            required onChange={e => update('departure', e.target.value)} />
        </span>
        {message('departure')}
        <small>{departureZone(input.departure)} · Now through the next 7 days</small>
      </label>
      {/* The typed departure keeps its clock time and is read in the newly chosen zone. */}
      <label>Time zone
        <span className="field">
          <select value={zone} onChange={event => { onZone(event.target.value); setBounds(departureWindow(new Date())) }}>
            {TIME_ZONES.map(({ id, name }) => <option key={id} value={id}>US {name}</option>)}
          </select>
        </span>
        <small>Every time in the plan is shown in this zone</small>
      </label>
      <label>Load weight
        <span className="field"><Weight />
          <input type="number" {...validation('load', 'Load weight')} value={input.load} required min="0" max="80000" step="any"
            onChange={e => update('load', e.target.value)} placeholder="0–80,000" /> lb
        </span>
        {message('load')}
      </label>
      <fieldset>
        <legend>Sampling interval</legend>
        <div className="interval">
          {[10, 25, 50].map(interval => <button key={interval} type="button"
            {...(interval === input.interval && validation('interval', 'Sampling interval'))}
            aria-pressed={input.interval === interval} onClick={() => update('interval', interval)}>
            {interval} mi
          </button>)}
        </div>
        {message('interval')}
      </fieldset>
      <label className="check">
        <input type="checkbox" checked={input.restBreaks ?? true} aria-invalid={!!issues.restBreaks}
          aria-describedby={issues.restBreaks ? 'restBreaks-error' : undefined}
          onChange={e => update('restBreaks', e.target.checked)} />
        <span>Include driver rest stops<small>FMCSA Hours of Service: 30-min break after 8 h, 10-h rest after 11 h of driving</small>
          {issues.restBreaks && <small className="field-error" id="restBreaks-error">{issues.restBreaks}</small>}</span>
      </label>
      {general && <p ref={feedback} className="trip-feedback" role="alert" tabIndex={-1}>{general}</p>}
      <button className="primary" type="submit">Compare routes <ArrowRight /></button>
    </form>
  </dialog>
}
