import { useEffect, useMemo, useRef, useState } from 'react'
import { CloudSun, Focus, Minus, Pause, Play, Plus } from 'lucide-react'
import L from 'leaflet'
import { HeatmapLayer } from './HeatmapLayer.js'
import { colors, dateTime, forecastFrames, levels, routeColors } from './planning.js'

function popup(route, point) {
  const box = document.createElement('div')
  const { wind_mph, rain_in_hr, snow_in_hr } = point.weather
  const value = (n, unit) => n == null ? 'Unavailable' : n + ' ' + unit
  const heading = document.createElement('strong')
  heading.textContent = route.label + ' · Mile ' + point.mile
  box.append(heading)
  for (const [name, description] of [
    ['Risk', point.risk.overall?.label ?? 'Unknown'],
    ['ETA', dateTime.format(new Date(point.eta))],
    ['Wind', value(wind_mph, 'mph')],
    ['Rain', value(rain_in_hr, 'in/hr')],
    ['Snow', value(snow_in_hr, 'in/hr')],
  ]) {
    const row = document.createElement('div')
    row.className = 'reading'
    const number = document.createElement('b')
    number.textContent = description
    row.append(name, number)
    box.append(row)
  }
  return box
}

function fit(map, routes) {
  if (!routes.length) return map.setView([39, -97], 4)
  const narrow = map.getSize().x < 580
  map.fitBounds(routes.flatMap(route => route.geometry), {
    paddingTopLeft: [narrow ? 38 : 72, 75], paddingBottomRight: [narrow ? 45 : 90, 138],
    maxZoom: 13, animate: false,
  })
}

function Forecast({ routes, heatmap }) {
  const [hour, setHour] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [visible, setVisible] = useState(true)
  const frames = useMemo(() => forecastFrames(routes), [routes])
  const time = routes[0].heatmap.hours[hour]

  useEffect(() => {
    heatmap.current.setPoints(visible ? frames[hour] : [])
  }, [heatmap, frames, hour, visible])

  useEffect(() => {
    if (!playing) return
    const timer = setInterval(() => setHour(value => (value + 1) % 49), 700)
    return () => clearInterval(timer)
  }, [playing])

  return <section className="forecast floating">
    <div className="forecast-head">
      <CloudSun size={18} /><strong>Weather forecast</strong>
      <output htmlFor="forecast">+{hour}h</output>
      <span>{frames[hour].length ? dateTime.format(new Date(time)) : 'No data'}</span>
      <button type="button" role="switch" aria-checked={visible} aria-label="Weather heatmap"
        onClick={() => { setVisible(!visible); setPlaying(false) }}>
        <span>Heatmap</span><i />
      </button>
    </div>
    <div className="timeline">
      <button className="play" aria-label={playing ? 'Pause forecast' : 'Play forecast'}
        onClick={() => { setPlaying(!playing); setVisible(true) }}>
        {playing ? <Pause size={15} fill="currentColor" /> : <Play size={15} fill="currentColor" />}
      </button>
      <div>
        <input type="range" min="0" max="48" step="1" id="forecast" aria-label="Forecast hour"
          value={hour} style={{ '--progress': hour / 48 * 100 + '%' }}
          onChange={e => { setHour(+e.target.value); setPlaying(false); setVisible(true) }} />
        <div className="ticks">{[0, 12, 24, 36, 48].map(h => <span key={h}>{h}h</span>)}</div>
      </div>
    </div>
  </section>
}

export default function TripMap({ routes, selected, onSelect, planId }) {
  const container = useRef(null)
  const map = useRef(null)
  const heatmap = useRef(null)
  const paths = useRef([])
  const [tileError, setTileError] = useState(false)
  const [ready, setReady] = useState(false)

  useEffect(() => {
    const instance = L.map(container.current, {
      zoomControl: false, zoomSnap: 0.1, zoomDelta: 0.5, minZoom: 2,
      renderer: L.canvas({ tolerance: L.Browser.touch ? 5 : 1 }), attributionControl: false,
    }).setView([39, -97], 4)
    map.current = instance
    L.control.attribution({ prefix: false }).addTo(instance)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19, className: 'basemap',
    }).on('tileerror', () => setTileError(true)).on('tileload', () => setTileError(false)).addTo(instance)
    heatmap.current = new HeatmapLayer().addTo(instance)
    setReady(true)
    return () => instance.remove()
  }, [])

  useEffect(() => {
    const instance = map.current
    const layers = L.layerGroup().addTo(instance)
    if (!routes.length) heatmap.current.setPoints([])
    paths.current = routes.map(route => {
      const id = route.route_id
      const color = routeColors[id]
      const outline = L.polyline(route.geometry, { color: 'white', weight: 8, interactive: false }).addTo(layers)
      const path = L.polyline(route.geometry, { color, weight: 5, dashArray: route.is_recommended ? null : '10 6' })
        .on('click', () => onSelect(id)).addTo(layers)
      const markers = route.checkpoints.map((point, i) => {
        const endpoint = i === 0 || i === route.checkpoints.length - 1
        const marker = L.circleMarker([point.lat, point.lon], {
          radius: endpoint ? 8 : 5, color: 'white', weight: 2, fillOpacity: 1,
          fillColor: colors[point.risk.overall?.level] ?? '#64748b',
        }).bindPopup(() => popup(route, point), { autoPanPaddingBottomRight: [30, 140] })
          .on('click', () => onSelect(id)).addTo(layers)
        if (endpoint) marker.bindTooltip(i ? 'Destination' : 'Origin', {
          permanent: route === routes[0], direction: 'top', offset: [0, -9],
        })
        return marker
      })
      return { id, path, markers, outline }
    })
    fit(instance, routes)
    const observer = new ResizeObserver(() => {
      instance.invalidateSize()
      fit(instance, routes)
    })
    observer.observe(container.current)
    return () => { observer.disconnect(); layers.remove() }
  }, [routes, onSelect])

  useEffect(() => {
    for (const { id, path, outline, markers } of paths.current) {
      const active = id === selected
      path.setStyle({ weight: active ? 6 : 4, opacity: active ? 1 : 0.85 })
      outline.setStyle({ weight: active ? 9 : 7 })
      if (active) {
        outline.bringToFront()
        path.bringToFront()
        markers.forEach(marker => marker.bringToFront())
      }
    }
  }, [routes, selected])

  return <div className="map-wrap">
    <div ref={container} className="map" aria-label="Trip routes and weather checkpoints" />
    <div className="legend floating">
      {levels.map((name, i) => <span key={name}><i style={{ background: colors[i] }} />{name}</span>)}
    </div>
    <div className="controls floating">
      <button aria-label="Zoom in" onClick={() => map.current.zoomIn()}><Plus /></button>
      <button aria-label="Zoom out" onClick={() => map.current.zoomOut()}><Minus /></button>
      <button aria-label="Fit all routes" onClick={() => fit(map.current, routes)}><Focus /></button>
    </div>
    {tileError && <small className="tile-error">Some map tiles are unavailable</small>}
    {ready && routes.length > 0 && <Forecast key={planId} routes={routes} heatmap={heatmap} />}
  </div>
}
