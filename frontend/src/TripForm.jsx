import { useEffect, useRef, useState } from 'react'
import { ArrowDownUp, ArrowRight, Weight, X } from 'lucide-react'
import PlaceField from './PlaceField.jsx'
import { departureWindow } from './planning.js'

export default function TripForm({ initial, onSubmit, onClose, error }) {
  const dialog = useRef(null)
  const [input, setInput] = useState(initial)
  const [bounds, setBounds] = useState(() => departureWindow(new Date()))
  const update = (key, value) => setInput(prev => ({ ...prev, [key]: value }))
  useEffect(() => {
    dialog.current.showModal()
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
        <PlaceField name="Origin" value={input.origin} onChange={value => update('origin', value)} />
        <button className="swap icon" aria-label="Swap origin and destination" type="button"
          onClick={() => setInput({ ...input, origin: input.destination, destination: input.origin })}>
          <ArrowDownUp />
        </button>
        <PlaceField name="Destination" value={input.destination} onChange={value => update('destination', value)} />
      </div>
      <label>Departure
        <span className="field">
          <input type="datetime-local" value={input.departure} {...bounds}
            required onChange={e => update('departure', e.target.value)} />
        </span>
        <small>Local time · Now through the next 7 days</small>
      </label>
      <label>Load weight
        <span className="field"><Weight />
          <input type="number" value={input.load} required min="0" max="80000" step="any"
            onChange={e => update('load', e.target.value)} placeholder="0–80,000" /> lb
        </span>
      </label>
      <fieldset>
        <legend>Sampling interval</legend>
        <div className="interval">
          {[10, 25, 50].map(interval => <button key={interval} type="button"
            aria-pressed={input.interval === interval} onClick={() => update('interval', interval)}>
            {interval} mi
          </button>)}
        </div>
      </fieldset>
      {error && <p role="alert">{error}</p>}
      <button className="primary" type="submit">Compare routes <ArrowRight /></button>
    </form>
  </dialog>
}
