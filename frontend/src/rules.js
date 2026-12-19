// The backend runs the brief's rules on fixed cases with its real risk engine.
const CRITERIA = {
  severe_miles: 'Fewest Severe miles',
  high_miles: 'Fewest High miles',
  average_risk: 'Lowest average risk',
  travel_time: 'Shortest travel time',
  only_eligible: 'Only route without No Travel miles',
}

export const criterionLabel = name => CRITERIA[name] ?? name

export function summarizeRules(report) {
  const cases = report.sections.flatMap(section => section.cases)
  return { passed: cases.filter(c => c.passed).length, total: cases.length, allPassed: cases.every(c => c.passed) }
}

export async function fetchRulesCheck(signal) {
  const response = await fetch('/api/rules/check/', { signal })
  if (!response.ok) throw new Error('Rules check unavailable (HTTP ' + response.status + '). Try again later.')
  return (await response.json()).data
}
