import { useEffect, useState } from 'react'
import { versionLabel } from './planning.js'

// The deployed release and commit, from /api/health/, so each update is visible.
export default function AppVersion() {
  const [info, setInfo] = useState(null)
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/health/', { signal: controller.signal })
      .then(response => response.ok ? response.json() : null)
      .then(body => setInfo(body?.data ?? null))
      .catch(() => {})
    return () => controller.abort()
  }, [])
  const label = versionLabel(info)
  if (!label) return null
  return <span className="version" title={'Release ' + info.version + ', commit ' + info.commit}>{label}</span>
}
