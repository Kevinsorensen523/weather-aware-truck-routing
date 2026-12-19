import { useEffect, useId, useRef, useState } from 'react'
import { CircleDot, MapPin } from 'lucide-react'
import { canSuggest, placeLabel, suggestions, SuggestionLimitError } from './places.js'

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

  function close() {
    current.current?.abort()
    setSearching(false)
    setActive(-1)
    setMatches([])
    setStatus('')
  }

  function choose(place) {
    close()
    onChange(place)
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
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      if (!canSuggest(text)) return
      event.preventDefault()
      setSearching(true)
      if (!matches.length) return
      const next = event.key === 'ArrowDown' ? active + 1 : active < 0 ? -1 : active - 1
      setActive((next + matches.length) % matches.length)
    } else if (event.key === 'Enter' && matches[active]) {
      event.preventDefault()
      choose(matches[active])
    }
  }

  return <div className="place">
    <label htmlFor={id}>{name}</label>
    <div className="field">
      {name === 'Origin' ? <CircleDot /> : <MapPin />}
      <input id={id} value={text} role="combobox" aria-autocomplete="list" autoComplete="off"
        aria-invalid={!!error} aria-describedby={error ? id + '-error' : undefined}
        aria-expanded={open && matches.length > 0} aria-controls={id + '-list'}
        aria-activedescendant={active >= 0 ? id + '-' + active : undefined}
        placeholder="City, address or coordinates" required maxLength={200}
        onChange={e => { close(); onChange(e.target.value); setSearching(true) }}
        onBlur={close} onKeyDown={keyDown} />
    </div>
    {error && <small id={id + '-error'} className="field-error">{error}</small>}
    <div className="suggestions" hidden={!open || (!matches.length && !status)}>
      <div role="listbox" aria-label={name + ' suggestions'} id={id + '-list'}>
        {matches.map((place, i) => <div role="option" id={id + '-' + i} key={place.label}
          aria-selected={active === i} onMouseDown={event => event.preventDefault()}
          onClick={() => choose(place)}>
          <MapPin size={16} /><span><Match label={place.label} query={text.trim()} /></span>
        </div>)}
      </div>
      <div role="status">{status}</div>
    </div>
  </div>
}
