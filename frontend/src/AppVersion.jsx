import { useEffect, useRef, useState } from 'react'
import { Sparkles, X } from 'lucide-react'
import { versionLabel } from './planning.js'
import { changelog, hasUnseen, markSeen, releasesUpTo, seenVersion } from './changelog.js'

// The deployed release and commit, from /api/health/, so each update is visible.
// Clicking it opens "What's new"; a dot marks a release not opened yet.
export default function AppVersion() {
  const [info, setInfo] = useState(null)
  const [seen, setSeen] = useState(seenVersion)
  const dialog = useRef(null)
  // The notes are rendered only while the dialog is open, so they never sit in the page.
  const [isOpen, setIsOpen] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/health/', { signal: controller.signal })
      .then(response => response.ok ? response.json() : null)
      .then(body => setInfo(body?.data ?? null))
      .catch(() => {})
    return () => controller.abort()
  }, [])
  const releases = releasesUpTo(changelog, info?.version)
  const latest = releases[0]?.version
  const unseen = hasUnseen(latest, seen)
  const label = versionLabel(info)
  function open() {
    setIsOpen(true)
    dialog.current.showModal()
    if (!latest) return
    markSeen(latest)
    setSeen(latest)
  }
  return <>
    <button className={'version' + (unseen ? ' unseen' : '')} onClick={open}
      title={info ? 'Release ' + info.version + ', commit ' + info.commit : "What's new"}
      aria-label={"What's new" + (label ? ', ' + label : '') + (unseen ? ', new update' : '')}>
      <Sparkles size={12} aria-hidden="true" />{label && <span>{label}</span>}
    </button>
    <dialog ref={dialog} className="whats-new" aria-labelledby="whats-new-title" onClose={() => setIsOpen(false)}>
      {isOpen && <>
      <button className="icon" aria-label="Close what's new" onClick={() => dialog.current.close()}><X /></button>
      <h2 id="whats-new-title"><Sparkles size={18} />What's new</h2>
      {releases.length > 0 && <p>Latest: <b>{releases[0].summary}</b></p>}
      <ol>{releases.map((release, index) => <li key={release.version}>
        <details open={index === 0 || undefined}>
          <summary>
            <span className="release">v{release.version}</span>
            {index === 0 && <span className="latest">Latest</span>}
            {release.version === info?.version && <small>running now</small>}
            <span className="release-summary">{release.summary}</span>
          </summary>
          <ul>{release.items.map(item => <li key={item}>{item}</li>)}</ul>
        </details>
      </li>)}</ol>
      </>}
    </dialog>
  </>
}
