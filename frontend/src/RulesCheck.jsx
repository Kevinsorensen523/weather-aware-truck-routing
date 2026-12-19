import { useState } from 'react'
import { criterionLabel, fetchRulesCheck, summarizeRules } from './rules.js'

function Outcome({ actual }) {
  if (actual.level) return <span>{actual.level}</span>
  return <span>{'Route ' + actual.recommended + ' · decided by ' + criterionLabel(actual.decided_by)}</span>
}

function Section({ section }) {
  return <details open={section.id === 'recommendation'}>
    <summary>{section.title}</summary>
    <ul>{section.cases.map(c => <li key={c.name} className={c.passed ? 'pass' : 'fail'}>
      <b aria-label={c.passed ? 'Passed' : 'Failed'}>{c.passed ? '✓' : '✗'}</b>
      <span>{c.name}</span>
      <small>Result: <Outcome actual={c.actual} /></small>
    </li>)}</ul>
  </details>
}

export default function RulesCheck() {
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function run() {
    setBusy(true)
    setError('')
    try {
      setReport(await fetchRulesCheck())
    } catch (failure) {
      setReport(null)
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  const summary = report && summarizeRules(report)
  return <section className="rules-check" aria-label="Rules check">
    <button onClick={run} disabled={busy}>{busy ? 'Checking…' : 'Run rules check'}</button>
    <small>Runs each rule above on fixed cases through the same backend risk engine that ranks live routes.</small>
    {error && <p role="alert">{error}</p>}
    {summary && <p className={summary.allPassed ? 'pass' : 'fail'} role="status">
      {summary.allPassed ? 'All ' + summary.total + ' checks pass' : summary.passed + ' of ' + summary.total + ' checks pass'}
    </p>}
    {report?.sections.map(section => <Section key={section.id} section={section} />)}
  </section>
}
