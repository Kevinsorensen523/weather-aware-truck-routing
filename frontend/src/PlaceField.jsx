import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { CircleDot, History, MapPin, Truck } from 'lucide-react'
import { canSuggest, placeLabel, quickPlaces, recentPlaces, rememberPlace, suggestions, SuggestionLimitError } from './places.js'

function Match({ label, query }) {
  const start = label.toLowerCase().indexOf(query.toLowerCase())
  if (start < 0) return label
  const end = start + query.length
  return <>{label.slice(0, start)}<mark>{label.slice(start, end)}</mark>{label.slice(end)}</>
}

export default function PlaceField({ name, value, onChange, error }) {
  const id = useId()
  const [searching, setSearching] = useState(false)
  const [matches, setMatches] = useState([])
  const [status, setStatus] = useState('')
  const [active, setActive] = useState(-1)
  const current = useRef(null)
  const text = placeLabel(value)
  const open = searching && typeof value === 'string' && canSuggest(text)
  // Before three letters are typed, offer recent places and popular hubs instead of searching.
  const quick = useMemo(() => searching && typeof value === 'string' && !canSuggest(text)
    ? quickPlaces(/^[+\d.,\s-]+$/.test(text) ? '' : text, recentPlaces()) : [], [searching, value, text])
  const options = open ? matches : quick

  function close() {
    current.current?.abort()
    setSearching(false)
    setActive(-1)
    setMatches([])
    setStatus('')
  }

  function choose(place) {
    close()
    const { group, ...chosen } = place
    rememberPlace(chosen)
    onChange(chosen)
  }

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    current.current = controller
    const timer = setTimeout(async () => {
      setStatus('Searching US places…')
      try {
        const items = await suggestions(text, controller.signal)
        if (controller.signal.aborted) return
        setMatches(items)
        setStatus(items.length ? '' : 'No matches. You can still use this text.')
      } catch (error) {
        if (!controller.signal.aborted) {
          setStatus(error instanceof SuggestionLimitError ? error.message :
            'Suggestions unavailable. You can enter a location manually.')
        }
      }
    }, 300)
    return () => { clearTimeout(timer); controller.abort() }
  }, [open, text])

  useEffect(() => {
    if (active >= 0) document.getElementById(id + '-' + active)?.scrollIntoView({ block: 'nearest' })
  }, [active, id])

  function keyDown(event) {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape' && open) {
      event.preventDefault()
      close()
    } else if (event.key === 'Escape' && quick.length) {
      event.preventDefault()
      close()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      setSearching(true)
      if (!options.length) return
      const next = event.key === 'ArrowDown' ? active + 1 : active < 0 ? -1 : active - 1
      setActive((next + options.length) % options.length)
    } else if (event.key === 'Enter' && options[active]) {
      event.preventDefault()
      choose(options[active])
    }
  }

  return <div className="place">
    <label htmlFor={id}>{name}</label>
    <div className="field">
      {name === 'Origin' ? <CircleDot /> : <MapPin />}
      <input id={id} value={text} role="combobox" aria-autocomplete="list" autoComplete="off"
        aria-invalid={!!error} aria-describedby={error ? id + '-error' : undefined}
        aria-expanded={options.length > 0} aria-controls={id + '-list'}
        aria-activedescendant={active >= 0 ? id + '-' + active : undefined}
        placeholder="City, address or coordinates" required maxLength={200}
        onChange={e => { close(); onChange(e.target.value); setSearching(true) }}
        onFocus={() => setSearching(true)} onBlur={close} onKeyDown={keyDown} />
    </div>
    {error && <small id={id + '-error'} className="field-error">{error}</small>}
    <div className="suggestions" hidden={open ? !matches.length && !status : !quick.length}>
      <div role="listbox" aria-label={name + ' suggestions'} id={id + '-list'}>
        {options.map((place, i) => <div key={place.group + place.label} role="presentation">
          {place.group && place.group !== options[i - 1]?.group &&
            <small className="suggest-group" role="presentation">{place.group}</small>}
          <div role="option" id={id + '-' + i}
            aria-selected={active === i} onMouseDown={event => event.preventDefault()}
            onClick={() => choose(place)}>
            {place.group === 'Recent' ? <History size={16} /> : place.group ? <Truck size={16} /> : <MapPin size={16} />}
            <span><Match label={place.label} query={text.trim()} /></span>
          </div>
        </div>)}
      </div>
      {open && <div role="status">{status}</div>}
    </div>
  </div>
}
