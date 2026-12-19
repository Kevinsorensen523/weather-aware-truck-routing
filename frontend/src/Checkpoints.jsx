import { useEffect, useRef } from 'react'
import { Wind, CloudRain, Snowflake, ChevronRight, X } from 'lucide-react'
import { colors, dateTime, unknown } from './planning.js'

const readings = [
  { name: 'wind', Icon: Wind, key: 'wind_mph', unit: 'mph' },
  { name: 'rain', Icon: CloudRain, key: 'rain_in_hr', unit: 'in/hr' },
  { name: 'snow', Icon: Snowflake, key: 'snow_in_hr', unit: 'in/hr' },
]

export function Weather({ point }) {
  const { risk, weather } = point
  return <>
    <span className="point-title">
      <b>Mile {point.mile}</b>
      <span className="rating"><i style={{ background: colors[risk.overall?.level] ?? unknown }} />
        {risk.overall?.label ?? 'Unknown'}
      </span>
    </span>
    <span className="eta">ETA {dateTime.format(new Date(point.eta))}</span>
    <span className="readings">
      {readings.map(({ name, Icon, key, unit }) => <span key={name}>
        <span><Icon size={14} />{name}</span>
        <b>{weather[key] == null ? '—' : Number(weather[key].toFixed(3)) + ' ' + unit}</b>
        <span>{risk[name]?.label ?? 'Unknown'}</span>
      </span>)}
    </span>
    {weather.gust_mph != null && <span className="gusts" title="Gusts are shown for information only; risk uses sustained wind.">
      <Wind size={14} aria-hidden="true" />Gusts {Math.round(weather.gust_mph)} mph
      <small>supplementary, not used for risk</small>
    </span>}
    {risk.drivers?.length > 0 && <span className="drivers">Driven by {risk.drivers.join(', ')}</span>}
  </>
}

export function Checkpoints({ route, onPoint, close }) {
  const dialog = useRef(null)
  useEffect(() => { dialog.current.showModal() }, [])
  return <dialog ref={dialog} className="checkpoints" aria-labelledby="points-title" onCancel={close}>
    <div className="heading">
      <h2 id="points-title">{route.label} checkpoints</h2>
      <button className="icon" aria-label="Close checkpoints" onClick={close}><X /></button>
    </div>
    <p>Choose a checkpoint to show its arrival forecast on the map.</p>
    <ol>{route.checkpoints.map(point => <li key={point.index}>
      <button onClick={() => { close(); onPoint(route, point) }}>
        <Weather point={point} /><ChevronRight size={16} />
      </button>
    </li>)}</ol>
  </dialog>
}
