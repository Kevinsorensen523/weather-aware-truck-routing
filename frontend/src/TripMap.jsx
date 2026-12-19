import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Focus, Minus, Navigation, Plus, X } from 'lucide-react'
import L from 'leaflet'
import { HeatmapLayer } from './HeatmapLayer.js'
import { colors, dateTime, glowAt, glowDetails, levels, positionAlong, roadAt, routeColors, secondsAtHour, sliceAlong, tripKnots, truckAt, unknown } from './planning.js'
import { Weather } from './Checkpoints.jsx'
import Forecast from './Forecast.jsx'
import { pointWindows } from './avoid.js'
import { zoneFormat } from './timeZone.js'
import DriverPanel from './DriverPanel.jsx'

function fit(map, routes) {
  if (!routes.length) return map.setView([39, -97], 4)
  const narrow = map.getSize().x < 580
  map.fitBounds(routes.flatMap(route => route.geometry), {
    paddingTopLeft: [narrow ? 42 : 88, narrow ? 88 : 110],
    paddingBottomRight: [narrow ? 49 : 88, narrow ? 156 : 196],
    maxZoom: 13, animate: false,
  })
}

function drawRoute(group, route, select, onPoint, names) {
  const id = route.route_id
  const color = routeColors[id]
  const outline = L.polyline(route.geometry, { color: '#071625', interactive: false }).addTo(group)
  // Clicks on routes and dots stay theirs and do not open the heatmap popup underneath.
  const path = L.polyline(route.geometry, { color, dashArray: route.is_recommended ? null : '9 7', bubblingMouseEvents: false })
    .on('click', () => select(id)).addTo(group)
  if (route.is_recommended && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const line = path.getElement()
    const length = line.getTotalLength()
    line.animate([{ strokeDasharray: length, strokeDashoffset: length },
      { strokeDasharray: length, strokeDashoffset: 0 }], { duration: 800, easing: 'ease-out' })
  }
  const markers = route.checkpoints.map((point, i) => {
    const endpoint = i === 0 || i === route.checkpoints.length - 1
    const marker = L.circleMarker([point.lat, point.lon], {
      pane: 'points', radius: endpoint ? 8 : 5, color: '#071424', weight: 2, fillOpacity: 1, bubblingMouseEvents: false,
      fillColor: colors[point.risk.overall?.level] ?? unknown,
    }).on('click', () => onPoint(route, point)).addTo(group)
    // A wider transparent hit target makes the small dots usable on touch screens.
    const target = L.circleMarker(marker.getLatLng(), {
      pane: 'points', radius: L.Browser.touch ? 11 : 7, opacity: 0, fillOpacity: 0, bubblingMouseEvents: false,
    }).on('click', () => onPoint(route, point)).addTo(group)
    if (endpoint && names) {
      const label = document.createElement('span')
      label.textContent = names[i ? 1 : 0]
      target.bindTooltip(label, { permanent: true, direction: 'top', offset: [0, -12], className: 'city-name' })
    }
    return [marker, target]
  }).flat()
  return { id, path, outline, markers }
}

// Side view facing east; flipped with CSS when the route heads west.
const truckSvg = `<svg viewBox="0 0 60 32" width="38" height="21" aria-hidden="true">
  <rect x="1" y="1" width="38" height="22" rx="3" fill="#7cd6ff" stroke="#071424" stroke-width="2"/>
  <path d="M40 6h10.5l8.5 9.5V23H40Z" fill="#3687ff" stroke="#071424" stroke-width="2"/>
  <path d="M43 9h6.5l5 5.5H43Z" fill="#071424"/>
  <g fill="#e8f0fb" stroke="#071424" stroke-width="2"><circle cx="11" cy="26" r="4.5"/>
  <circle cx="28" cy="26" r="4.5"/><circle cx="50" cy="26" r="4.5"/></g></svg>`

function truckMarker() {
  const icon = L.divIcon({ className: 'truck-marker', html: '<span>' + truckSvg + '</span>',
    iconSize: [38, 21], iconAnchor: [19, 24] })
  return L.marker([0, 0], { icon, interactive: false, keyboard: false, zIndexOffset: 1000 })
    .bindTooltip('', { direction: 'top', offset: [0, -24], className: 'truck-label' })
}

const TWEEN_MS = 650
// Close enough to read the road, far enough to see the next checkpoint.
const FOLLOW_ZOOM = 9

function truckLabel(route, hour, state) {
  if (state.arrived) return route.label + ' · arrived'
  if (state.stop) return route.label + ' · ' + (state.stop.kind === 'rest' ? '10-h rest' : '30-min break') + ' · mile ' + Math.round(state.mile)
  const road = roadAt(route, state.mile)
  return route.label + ' · +' + hour + 'h · mile ' + Math.round(state.mile) + (road ? ' · ' + road : '')
}

function stopMarker(stop) {
  const rest = stop.kind === 'rest'
  const icon = L.divIcon({ className: 'stop-marker' + (rest ? ' rest' : ''),
    html: '<span>' + (rest ? '10h' : '30m') + '</span>', iconSize: [30, 18], iconAnchor: [15, 9] })
  const when = zoneFormat({ weekday: 'short', hour: 'numeric', minute: '2-digit' }).format(new Date(stop.starts))
  return L.marker([stop.lat, stop.lon], { icon, keyboard: false })
    .bindTooltip((rest ? '10-hour off-duty rest' : '30-minute break') + ' · mile ' + Math.round(stop.mile)
      + (stop.road ? ' on ' + stop.road : '') + ' · from ' + when, { direction: 'top', offset: [0, -8] })
}

function MapPopup({ map, focus, close }) {
  const [box] = useState(() => document.createElement('div'))
  const { point, route } = focus
  useLayoutEffect(() => {
    const instance = map.current
    const location = L.latLng(point.lat, point.lon)
    if (focus.center) instance.panTo(location, { animate: false })
    const popup = L.popup({
      autoPanPaddingTopLeft: [12, 68], autoPanPaddingBottomRight: [12, 160],
      closeButton: false, minWidth: 230, maxWidth: 265, offset: [0, -6],
    }).setContent(box).setLatLng(location).openOn(instance)
    popup.on('remove', close)
    if (focus.center) box.querySelector('button').focus({ preventScroll: true })
    return () => { popup.off('remove', close); popup.remove() }
  }, [map, box, focus, point, close])
  return createPortal(<div className="point-popup">
    <button aria-label="Close checkpoint" onClick={close}><X size={16} /></button>
    <small>{route.label} · Checkpoint {point.index + 1}</small>
    <Weather point={point} />
  </div>, box)
}

// Glows only drawn within this share of their radius count as clicked.
const GLOW_HIT_SHARE = 0.7

function Level({ level }) {
  if (level == null) return <b className="glow-level"><i style={{ background: unknown }} />Unknown</b>
  return <b className="glow-level"><i style={{ background: colors[level] }} />{levels[level]}</b>
}

function GlowPopup({ map, details, hour, close }) {
  const [box] = useState(() => document.createElement('div'))
  const { lat, lon } = details
  useLayoutEffect(() => {
    const popup = L.popup({ closeButton: false, minWidth: 230, maxWidth: 265, offset: [0, -6],
      autoPanPaddingTopLeft: [12, 68], autoPanPaddingBottomRight: [12, 160] })
      .setContent(box).setLatLng([lat, lon]).openOn(map.current)
    popup.on('remove', close)
    return () => { popup.off('remove', close); popup.remove() }
  }, [map, box, lat, lon, close])
  const { route, mile, level, time, checkpoint, passLevel } = details
  const risky = pointWindows(route, details.point)
  return createPortal(<div className="point-popup glow-popup">
    <button aria-label="Close heatmap point" onClick={close}><X size={16} /></button>
    <small>{route.label} · mile {Math.round(mile)}</small>
    <p><span>Glow at +{hour}h{time && <> · {dateTime.format(new Date(time))}</>}</span><Level level={level} /></p>
    <p><span>When the truck passes · {dateTime.format(new Date(checkpoint.eta))}</span><Level level={passLevel} /></p>
    {risky.length > 0 && <p><span>High or worse here</span>{risky.map(w => <b key={w.start} className="glow-window">
      {levels[w.level]} · {dateTime.format(new Date(w.start))} – {dateTime.format(new Date(w.end))}</b>)}</p>}
    <em>Routes are ranked on the weather when the truck passes.</em>
  </div>, box)
}

export default function TripMap({ routes, selected, select, names, focus, close, onPoint, planId, highlight, zone }) {
  const container = useRef(null)
  const map = useRef(null)
  const heatmap = useRef(null)
  const paths = useRef([])
  const [tileError, setTileError] = useState(false)
  const [ready, setReady] = useState(false)
  const [hour, setHour] = useState(0)
  // The heatmap point last clicked, as { routeId, point }.
  const [glow, setGlow] = useState(null)
  const closeGlow = useCallback(() => setGlow(null), [])
  // Playback step length in ms while the forecast plays, else null (a short ease-out glide).
  const glide = useRef(null)
  const onHour = useCallback((next, stepMs) => { glide.current = stepMs; setHour(next) }, [])
  const truck = useRef(null)
  const shown = useRef({ routeId: null, seconds: 0 })
  const passed = useRef(null)
  // Follow mode keeps the map centred on the truck, like a navigation view.
  const [follow, setFollow] = useState(false)
  const following = useRef(false)
  following.current = follow

  useLayoutEffect(() => {
    const instance = L.map(container.current, {
      zoomControl: false, zoomSnap: 0.1, zoomDelta: 0.5, minZoom: 2, attributionControl: false,
    }).setView([39, -97], 4)
    map.current = instance
    // Checkpoint dots sit above every route line, including the grey driven part.
    instance.createPane('points').style.zIndex = 450
    L.control.attribution({ prefix: false }).addTo(instance)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19, className: 'basemap',
    }).on('tileerror', () => setTileError(true)).on('tileload', () => setTileError(false)).addTo(instance)
    heatmap.current = new HeatmapLayer().addTo(instance)
    truck.current = truckMarker()
    // The road already behind the truck: its arrival risk is history at the selected hour.
    passed.current = L.polyline([], { color: '#5b6b80', weight: 7, opacity: 0.9, interactive: false,
      className: 'passed-route' })
    // Preserve the driver's current zoom and center across viewport changes.
    // Dragging the map hands control back to the user.
    instance.on('dragstart', () => setFollow(false))
    instance.on('click', event => {
      const layer = heatmap.current
      const spot = glowAt(layer.points, s => instance.latLngToContainerPoint([s.lat, s.lon]),
        event.containerPoint, layer.radius() * GLOW_HIT_SHARE)
      setGlow(spot && { routeId: spot.routeId, point: spot.point })
    })
    const observer = new ResizeObserver(() => instance.invalidateSize({ animate: false }))
    observer.observe(container.current)
    setReady(true)
    return () => { observer.disconnect(); instance.remove() }
  }, [])

  useEffect(() => {
    const instance = map.current
    const layers = L.layerGroup().addTo(instance)
    if (!routes.length) heatmap.current.setPoints([])
    setFollow(false)
    setGlow(null)
    fit(instance, routes)
    paths.current = routes.map((route, i) => drawRoute(layers, route, select, onPoint, i === 0 ? names : null))
    return () => { layers.remove() }
  }, [routes, names, select, onPoint])

  useEffect(() => {
    for (const { id, path, outline, markers } of paths.current) {
      const active = id === selected
      path.setStyle({ weight: active ? 6 : 4, opacity: active ? 1 : 0.9 })
      outline.setStyle({ weight: active ? 9 : 6 })
      if (active) {
        outline.bringToFront()
        path.bringToFront()
        markers.forEach(marker => marker.bringToFront())
      }
    }
  }, [routes, selected])

  // Rest stops of the selected route.
  useEffect(() => {
    const route = routes.find(r => r.route_id === selected)
    if (!route?.rest_stops?.length) return
    const group = L.layerGroup(route.rest_stops.map(stopMarker)).addTo(map.current)
    return () => { group.remove() }
    // zone: the stop tooltips show their times in the chosen time zone.
  }, [routes, selected, zone])

  // A road chosen in the road list is highlighted along the real geometry.
  useEffect(() => {
    const route = routes.find(r => r.route_id === highlight?.routeId)
    if (!route) return
    const total = route.checkpoints.at(-1).mile || 1
    const line = sliceAlong(route.geometry, highlight.from_mile / total, highlight.to_mile / total)
    setFollow(false)
    const layer = L.polyline(line, { color: '#ffe066', weight: 10, opacity: 0.85, interactive: false })
      .bindTooltip(highlight.road, { permanent: true, direction: 'center', className: 'road-label' })
      .addTo(map.current)
    map.current.fitBounds(layer.getBounds(), { padding: [80, 80], maxZoom: 12 })
    return () => { layer.remove() }
  }, [routes, highlight])

  // The truck shows where the selected route's vehicle is at the forecast hour. It glides
  // between hours along the road (time-based, so it pauses during rest stops).
  useEffect(() => {
    const marker = truck.current
    const route = routes.find(r => r.route_id === selected) ?? routes[0]
    if (!route?.geometry?.length) { marker.remove(); passed.current.remove(); return }
    const knots = tripKnots(route)
    const target = secondsAtHour(route, hour)
    const from = shown.current.routeId === route.route_id ? shown.current.seconds : target
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches
    const place = seconds => {
      const state = truckAt(route, seconds, knots)
      const spot = positionAlong(route.geometry, state.fraction)
      marker.setLatLng([spot.lat, spot.lon]).addTo(map.current)
      passed.current.setLatLngs(state.fraction > 0 ? sliceAlong(route.geometry, 0, state.fraction) : [])
        .addTo(map.current)
      marker.getElement()?.classList.toggle('westbound', spot.westbound)
      if (following.current) map.current.panTo([spot.lat, spot.lon], { animate: false })
      shown.current = { routeId: route.route_id, seconds }
      return state
    }
    const finish = () => {
      const state = place(target)
      marker.setTooltipContent(truckLabel(route, hour, state))
      // At hour 0 the truck sits on the origin, whose name label is already shown.
      if (hour > 0 && !marker.isTooltipOpen()) marker.openTooltip()
      if (hour === 0) marker.closeTooltip()
    }
    if (still || from === target) { finish(); return }
    let frame
    const began = performance.now()
    const length = glide.current ?? TWEEN_MS
    const step = now => {
      const t = Math.min((now - began) / length, 1)
      if (t >= 1) { finish(); return }
      // Playback moves at a steady pace across the whole step; a manual change eases out.
      const eased = glide.current ? t : 1 - (1 - t) ** 3
      place(from + (target - from) * eased)
      frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [routes, selected, hour])

  // Entering follow mode zooms in on the truck once; later moves only pan.
  useEffect(() => {
    if (!follow || !truck.current) return
    const instance = map.current
    instance.setView(truck.current.getLatLng(), Math.max(instance.getZoom(), FOLLOW_ZOOM), { animate: false })
  }, [follow])

  const route = routes.find(r => r.route_id === selected) ?? routes[0]
  const glowInfo = glow && !focus ? glowDetails(routes, glow, hour) : null

  return <section className="map-wrap" aria-label="Trip map">
    <div ref={container} className="map" aria-label="Routes and weather checkpoints" />
    <div className="legend glass">
      {[...levels, 'Unknown'].map((name, i) => <span key={name}>
        <i style={{ background: colors[i] ?? unknown }} />{name}
      </span>)}
      {routes.some(route => route.rest_stops?.length > 0) && <>
        <span className="legend-stop" title="FMCSA: 30-minute break after 8 hours of driving">
          <b className="stop-pill">30m</b>Break</span>
        <span className="legend-stop" title="FMCSA: 10-hour off-duty rest after 11 hours of driving">
          <b className="stop-pill rest">10h</b>Rest</span>
      </>}
    </div>
    <div className="controls glass">
      <button aria-label="Zoom in" onClick={() => map.current.zoomIn()}><Plus /></button>
      <button aria-label="Zoom out" onClick={() => map.current.zoomOut()}><Minus /></button>
      <button aria-label="Fit all routes" onClick={() => { close(); setFollow(false); fit(map.current, routes) }}><Focus /></button>
      {routes.length > 0 && <button aria-label="Follow truck" aria-pressed={follow} className={follow ? 'on' : ''}
        onClick={() => { close(); setFollow(!follow) }}><Navigation /></button>}
    </div>
    {tileError && <small className="tile-error">Some map tiles are unavailable</small>}
    {ready && routes.length > 0 && <Forecast key={planId} routes={routes} heatmap={heatmap} onHour={onHour} />}
    {follow && route && <DriverPanel route={route} hour={hour} onPoint={onPoint} onClose={() => setFollow(false)} />}
    {focus && <MapPopup map={map} focus={focus} close={close} />}
    {glowInfo && <GlowPopup map={map} details={glowInfo} hour={hour} close={closeGlow} />}
  </section>
}
