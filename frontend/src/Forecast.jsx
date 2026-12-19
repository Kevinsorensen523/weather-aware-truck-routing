import { useEffect, useLayoutEffect, useMemo, useState } from 'react'
import { CloudSun, Pause, Play } from 'lucide-react'
import { PLAYBACK_SPEEDS, dateTime, forecastFrames, forecastSpan, forecastTicks, hourStepMs, nextSpeed } from './planning.js'

export default function Forecast({ routes, heatmap, onHour }) {
  const [hour, setHour] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(PLAYBACK_SPEEDS[0])
  const [visible, setVisible] = useState(true)
  const frames = useMemo(() => forecastFrames(routes), [routes])
  const span = useMemo(() => forecastSpan(routes), [routes])
  const time = dateTime.format(new Date(routes[0].heatmap.hours[hour]))

  useLayoutEffect(() => {
    heatmap.current.setPoints(visible ? frames[hour] : [])
  }, [heatmap, frames, hour, visible])

  // While playing, the map glides the truck for the whole step so it moves without pausing.
  useEffect(() => { onHour?.(hour, playing ? hourStepMs(speed) : null) }, [hour, onHour, playing, speed])

  useEffect(() => {
    if (!playing) return
    const timer = setInterval(() => setHour(value => (value + 1) % (span + 1)), hourStepMs(speed))
    return () => clearInterval(timer)
  }, [playing, speed, span])

  return <section className="forecast glass" aria-label="Weather forecast">
    <div className="forecast-head">
      <CloudSun size={20} /><strong>Weather forecast</strong>
      <output htmlFor="forecast">+{hour}h</output>
      <span>{time}</span>
      <button type="button" role="switch" aria-checked={visible} aria-label="Weather heatmap"
        onClick={() => { setVisible(!visible); setPlaying(false) }}>Heatmap<i /></button>
    </div>
    <div className="timeline">
      <button className="play" aria-label={playing ? 'Pause forecast' : 'Play forecast'}
        onClick={() => { setPlaying(!playing); setVisible(true) }}>
        {playing ? <Pause size={16} fill="currentColor" /> : <Play size={16} fill="currentColor" />}
      </button>
      <div>
        <input type="range" min="0" max={span} id="forecast" aria-label="Forecast hour"
          aria-valuetext={'+' + hour + ' hours, ' + time}
          value={hour} style={{ '--progress': hour / span * 100 + '%' }}
          onChange={e => { setHour(+e.target.value); setPlaying(false); setVisible(true) }} />
        <div className="ticks">{forecastTicks(span).map(h => <span key={h} style={{ left: h / span * 100 + '%' }}>{h}h</span>)}</div>
      </div>
      <button className="speed" onClick={() => setSpeed(nextSpeed(speed))}
        aria-label={'Playback speed ' + speed + 'x. Change speed'}>{speed}×</button>
    </div>
    <small>{frames[hour].length ? '' : 'Weather unavailable for this hour. '}
      Glow: every point at the selected hour. Dots and risk strip: when the truck passes. Grey road: already driven.</small>
  </section>
}
