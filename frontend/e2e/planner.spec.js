import { test, expect } from 'playwright/test'
import { sampleTrip } from '../src/sample.js'

const places = '**/api/places/suggest/**'
const planUrl = '**/api/routes/plan/'
const chicago = { label: 'Chicago, Illinois, United States', lat: 41.8755616, lon: -87.6244212 }
const button = (page, name) => page.getByRole('button', { name, exact: true })
const field = (page, name) => page.getByRole('combobox', { name })
const sample = () => {
  const { plan } = sampleTrip()
  return { ...plan, sample: false }
}

test.beforeEach(async ({ context, page }) => {
  // Avoid external traffic and keep the map deterministic in CI.
  await context.route('https://tile.openstreetmap.org/**', route => route.fulfill({
    contentType: 'image/svg+xml',
    body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"/>',
  }))
  await context.route('**/api/**', route => route.abort())
  await page.goto('/')
  await page.getByRole('button', { name: 'View sample trip', exact: true }).click()
  await expect(page.locator('.card').getByText('Recommended', { exact: true })).toBeVisible()
})

test('keyboard access to checkpoint forecasts and the risk strip', async ({ page }) => {
  await page.getByRole('button', { name: /Route C/ }).press('Enter')
  await button(page, 'View 15 checkpoints').press('Enter')
  const row = page.getByRole('dialog').getByRole('button', { name: /Mile 400/ })
  await expect(row).toContainText('50 mph')
  await row.press('Enter')
  const popup = page.locator('.point-popup')
  await expect(popup).toContainText('Driven by wind')
  await expect(popup).toContainText('0.27 in/hr')
  await expect(popup).toContainText('Severe')
  await button(page, 'Close checkpoint').press('Enter')
  const strip = page.getByRole('group', { name: /Route C risks/ })
  await strip.getByRole('button').first().press('ArrowRight')
  await expect(strip.getByRole('button').nth(1)).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(popup).toContainText('Mile 100')
})

test('scrubbing keeps the same map, route and arrival forecast', async ({ page }) => {
  const slider = page.getByRole('slider', { name: 'Forecast hour' })
  const canvas = page.locator('.forecast-canvas')
  await page.evaluate(() => {
    window.original = ['.leaflet-map-pane', '.forecast-canvas', '.leaflet-overlay-pane path']
      .map(selector => document.querySelector(selector))
  })
  const pixels = () => canvas.evaluate(node => node.toDataURL())
  await page.waitForFunction(() => {
    const node = document.querySelector('.forecast-canvas')
    return node.getContext('2d').getImageData(0, 0, node.width, node.height).data.some(value => value)
  })
  const first = await pixels()
  await slider.press('End')
  await expect(slider).toHaveValue('48')
  await expect.poll(async () => (await pixels()) !== first).toBe(true)
  await slider.press('Home')
  await expect.poll(async () => (await pixels()) === first).toBe(true)
  await button(page, 'Play forecast').click()
  await expect(slider).not.toHaveValue('0')
  await button(page, 'Pause forecast').click()
  await page.getByRole('switch').click()
  await expect(page.getByRole('switch')).not.toBeChecked()
  expect(await page.evaluate(() => window.original.every(element => element.isConnected))).toBe(true)
  await expect(page.locator('.card').getByText('Recommended', { exact: true })).toBeVisible()
})

test('zoom and center survive a viewport resize', async ({ page }) => {
  const offset = () => page.evaluate(() => {
    const label = document.querySelector('.city-name').getBoundingClientRect()
    const map = document.querySelector('.map').getBoundingClientRect()
    return [label.x - map.x - map.width / 2, label.y - map.y - map.height / 2]
  })
  const initial = await offset()
  await button(page, 'Zoom in').click()
  await expect.poll(async () => Math.abs((await offset())[0] - initial[0])).toBeGreaterThan(50)
  await expect(page.locator('.leaflet-zoom-anim')).toHaveCount(0)
  const before = await offset()
  await page.setViewportSize({ width: 1250, height: 790 })
  await expect.poll(async () => {
    const after = await offset()
    return Math.max(...after.map((value, index) => Math.abs(value - before[index])))
  }).toBeLessThan(2)
})

test('selected coordinates follow a swap and a typed edit clears them', async ({ page }) => {
  await page.route(places, route => route.fulfill({
    json: { success: true, data: { suggestions: [chicago] } },
  }))
  const plans = []
  await page.route(planUrl, route => {
    plans.push(route.request().postDataJSON())
    return route.fulfill({ json: { success: true, data: sample() } })
  })
  await button(page, 'Edit trip').click()
  const origin = field(page, 'Origin')
  await origin.fill('Chica')
  await expect(page.getByRole('listbox', { name: 'Origin suggestions' }).getByRole('option')).toHaveCount(1)
  await origin.press('ArrowDown')
  await origin.press('Enter')
  await expect(origin).toHaveValue(chicago.label)
  await button(page, 'Swap origin and destination').click()
  await button(page, 'Compare routes').click()
  await expect(button(page, 'Edit trip')).toBeVisible()
  expect(plans[0]).toMatchObject({ destination: '41.8755616,-87.6244212', origin: 'Kansas City, MO' })
  await button(page, 'Edit trip').click()
  await field(page, 'Destination').fill('Chicago Heights')
  await button(page, 'Compare routes').click()
  await expect(button(page, 'Edit trip')).toBeVisible()
  expect(plans[1].destination).toBe('Chicago Heights')
})

test('a 429 pauses suggestions across fields while free text still works', async ({ page }) => {
  let attempts = 0
  await page.route(places, route => {
    attempts++
    return route.fulfill({ status: 429, headers: { 'Retry-After': '60' } })
  })
  await page.route(planUrl, route => route.fulfill({ json: { success: true, data: sample() } }))
  await button(page, 'Edit trip').click()
  for (const [name, value] of [['Origin', 'Boston'], ['Destination', 'Chicago']]) {
    await field(page, name).fill(value)
    await expect(page.getByText(/Suggestions paused/)).toBeVisible()
  }
  expect(attempts).toBe(1)
  await button(page, 'Compare routes').click()
  await expect(button(page, 'Load sample')).toBeVisible()
})

test('no stale recommendation on upstream error, empty results or No Travel', async ({ page }) => {
  const blocked = sample()
  blocked.advisory = 'No Travel conditions affect every route.'
  blocked.routes.forEach(route => {
    route.is_travelable = route.is_recommended = false
    route.segment_miles['No Travel'] = 50
  })
  const replies = [
    { status: 502, json: { success: false, error: { message: 'Weather service unavailable.' } } },
    { json: { success: true, data: { routes: [] } } },
    { json: { success: true, data: blocked } },
  ]
  await page.route(planUrl, route => route.fulfill(replies.shift()))
  await button(page, 'Edit trip').click()
  await button(page, 'Compare routes').click()
  // A 502 is temporary: no form, no stale recommendation, and a retry with the same trip.
  await expect(page.getByText('Service temporarily unavailable')).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.locator('.card').getByText('Recommended', { exact: true })).toHaveCount(0)
  await button(page, 'Try again').click()
  await expect(page.getByText('No routes found')).toBeVisible()
  await button(page, 'Edit trip').click()
  await button(page, 'Compare routes').click()
  await expect(page.getByText(blocked.advisory)).toBeVisible()
  await expect(page.locator('.card').getByText('Recommended', { exact: true })).toHaveCount(0)
})

test('insufficient distinct routes keeps inputs, focuses trip feedback and replans from Edit trip', async ({ page }) => {
  const sent = []
  await page.route(planUrl, route => {
    sent.push(route.request().postDataJSON())
    if (sent.length === 1) return route.fulfill({ status: 422, json: {
      success: false, data: null,
      error: { code: 'insufficient_distinct_routes',
        message: 'Three distinct routes could not be found. Try a different origin or destination.',
        details: { required_routes: 3, found_routes: 1 } },
    } })
    return route.fulfill({ json: { success: true, data: sample() } })
  })
  await button(page, 'Edit trip').click()
  const origin = field(page, 'Origin')
  const destination = field(page, 'Destination')
  const originValue = await origin.inputValue()
  const destinationValue = await destination.inputValue()
  await button(page, 'Compare routes').click()
  const feedback = page.getByRole('dialog').getByText('Three distinct routes could not be found. Try a different origin or destination. Found 1 of 3.', { exact: true })
  await expect(feedback).toBeFocused()
  await expect(origin).toHaveValue(originValue)
  await expect(destination).toHaveValue(destinationValue)
  await expect(origin).toHaveAttribute('aria-invalid', 'false')
  await expect(page.locator('.card')).toHaveCount(0)
  await button(page, 'Close planner').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByText('Three distinct routes could not be found. Try a different origin or destination. Found 1 of 3.', { exact: true })).toBeVisible()
  await button(page, 'Edit trip').click()
  await expect(origin).toHaveValue(originValue)
  await expect(destination).toHaveValue(destinationValue)
  await button(page, 'Compare routes').click()
  await expect(page.locator('.card')).toHaveCount(3)
  expect(sent).toHaveLength(2)
})

test('route comparison sits below the cards', async ({ page }) => {
  const comparison = page.locator('.route-comparison')
  await expect(comparison.locator('summary')).toHaveText('Route comparison')
  // Below the last route card, so the cards stay at the top of the panel.
  const lastCard = page.locator('.card').last()
  expect((await comparison.boundingBox()).y).toBeGreaterThan((await lastCard.boundingBox()).y)
})

test.describe('phone layout', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })
  test('trip panel and checkpoint work with touch', async ({ page }) => {
    const details = button(page, 'Trip details')
    await details.tap()
    await expect(button(page, 'Edit trip')).toBeHidden()
    await details.tap()
    await page.getByRole('group', { name: /Route C risks/ }).getByRole('button').nth(7).tap()
    await expect(page.locator('.point-popup')).toContainText('Mile 400')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  })
})

test('unknown stops focus one field at a time and preserve the rest of the trip', async ({ page }) => {
  const origin = field(page, 'Origin')
  const destination = field(page, 'Destination')
  await page.route(planUrl, route => {
    const trip = route.request().postDataJSON()
    const key = trip.origin === 'Unknown origin' ? 'origin' : 'destination'
    const query = trip[key]
    const message = "Could not find a location for '" + query + "'."
    return route.fulfill({ status: 422, json: {
      success: false, data: null,
      error: { code: 'location_not_found', message, details: { query, [key]: [message] } },
    } })
  })

  await button(page, 'Edit trip').click()
  await origin.fill('Unknown origin')
  await destination.fill('Unknown destination')
  await button(page, 'Compare routes').click()
  await expect(origin).toBeFocused()
  await expect(origin).toHaveAttribute('aria-invalid', 'true')
  await expect(origin).toHaveAccessibleDescription("Origin: Could not find a location for 'Unknown origin'.")
  await expect(destination).toHaveAttribute('aria-invalid', 'false')
  await expect(destination).toHaveValue('Unknown destination')

  await origin.fill('Denver, CO')
  await expect(origin).toHaveAttribute('aria-invalid', 'false')
  await button(page, 'Compare routes').click()
  await expect(destination).toBeFocused()
  await expect(destination).toHaveAttribute('aria-invalid', 'true')
  await expect(destination).toHaveAccessibleDescription("Destination: Could not find a location for 'Unknown destination'.")
  await expect(origin).toHaveValue('Denver, CO')
  await expect(origin).toHaveAttribute('aria-invalid', 'false')
  await destination.fill('Kansas City, MO')
  await expect(destination).not.toHaveAttribute('aria-describedby')
})

test('an upstream outage keeps the trip and recovers with Try again', async ({ page }) => {
  const sent = []
  const replies = [
    { status: 504, json: { success: false, data: null,
      error: { code: 'upstream_timeout', message: 'The weather service timed out.', details: {} } } },
    { json: { success: true, data: sample() } },
  ]
  await page.route(planUrl, route => {
    sent.push(route.request().postDataJSON())
    return route.fulfill(replies.shift())
  })
  await button(page, 'Edit trip').click()
  await button(page, 'Compare routes').click()
  const panel = page.locator('.outage')
  await expect(panel).toContainText('took too long')
  await expect(panel).toContainText('trip is kept')
  await expect(button(page, 'View sample trip')).toBeVisible()
  await expect(panel).toBeFocused()
  await button(page, 'Try again').click()
  await expect(page.locator('.card').getByText('Recommended', { exact: true })).toBeVisible()
  expect(sent).toHaveLength(2)
  expect(sent[1]).toEqual(sent[0])
})

test('View sample trip leaves the outage state', async ({ page }) => {
  await page.route(planUrl, route => route.fulfill({ status: 502, json: { success: false, data: null,
    error: { code: 'upstream_unavailable', message: 'The routing service is unreachable.', details: {} } } }))
  await button(page, 'Edit trip').click()
  await button(page, 'Compare routes').click()
  await button(page, 'View sample trip').click()
  await expect(page.locator('.outage')).toHaveCount(0)
  await expect(page.locator('.card').getByText('Recommended', { exact: true })).toBeVisible()
})

test('gusts appear in the checkpoint forecast as supplementary information', async ({ page }) => {
  const plan = sample()
  plan.routes.forEach(route => route.checkpoints.forEach((point, i) => {
    point.weather.gust_mph = i === 0 ? null : point.weather.wind_mph + 18.4
  }))
  await page.route(planUrl, route => route.fulfill({ json: { success: true, data: plan } }))
  await button(page, 'Edit trip').click()
  await button(page, 'Compare routes').click()
  await page.getByRole('button', { name: /Route C/ }).click()
  await button(page, 'View 15 checkpoints').click()
  const rows = page.getByRole('dialog').getByRole('button')
  await expect(rows.filter({ hasText: 'Mile 400' })).toContainText('Gusts 68 mph')
  await expect(rows.filter({ hasText: 'Mile 400' })).toContainText('not used for risk')
  await expect(rows.filter({ hasText: 'Mile 0' })).not.toContainText('Gusts')
})

test('route details show departure options, roads, rest stops and alerts', async ({ page }) => {
  const departures = page.getByRole('region', { name: 'Departure time' })
  // Sections start folded to keep the panel short; the summary line is always visible.
  await expect(departures).toContainText('Requested time is safest')
  await departures.getByText('Departure time').click()
  await expect(departures).toContainText('already the safest')
  await expect(departures.getByRole('listitem')).toHaveCount(5)

  const timing = page.getByRole('region', { name: 'Route A schedule' })
  await expect(timing).toContainText('driving + 0h 30m in 1 stop')
  await timing.getByText('Schedule', { exact: true }).click()
  await expect(timing.getByRole('listitem').filter({ hasText: '30-min break at mile 468 (I-70)' })).toContainText('drive again')
  await expect(timing).toContainText('Arrive')
  const roads = page.getByRole('region', { name: 'Roads on Route A' })
  await expect(roads).toContainText('I-70')
  await roads.getByText('Roads', { exact: true }).click()
  await expect(roads.getByRole('button', { name: /I-70/ })).toBeVisible()
  await expect(roads.getByRole('button', { name: /North Speer Boulevard/ })).toHaveCount(0)
  await roads.getByRole('button', { name: /Show all 6 roads/ }).click()
  await expect(roads.getByRole('button', { name: /North Speer Boulevard/ })).toBeVisible()
  await roads.getByRole('button', { name: /I-70/ }).click()
  await expect(page.locator('.road-label')).toHaveText('I-70')
  await expect(roads.getByRole('button', { name: /I-70/ })).toHaveAttribute('aria-pressed', 'true')

  await page.getByRole('button', { name: /Route C/ }).click()
  const alerts = page.getByRole('region', { name: 'Official weather alerts on Route C' })
  await expect(alerts).toContainText('High Wind Warning')
  await expect(alerts).toContainText('miles 300–450')
})

test('checkpoints explain the ETA and the forecast hour used', async ({ page }) => {
  await button(page, 'View 14 checkpoints').click()
  const row = page.getByRole('dialog').getByRole('button', { name: /Mile 100/ })
  await expect(row).toContainText('I-70')
  await expect(row).toContainText('58 mph')
  await expect(row).toContainText('driving')
  await expect(row).toContainText(/Forecast for .* \(nearest hour to the .* ETA\)/)
})

test('rest stops can be turned off for a trip', async ({ page }) => {
  let body
  await page.route(planUrl, async route => {
    body = route.request().postDataJSON()
    await route.fulfill({ json: { success: true, data: sample(), error: null } })
  })
  await button(page, 'Edit trip').click()
  const option = page.getByRole('checkbox', { name: /Include driver rest stops/ })
  await expect(option).toBeChecked()
  await option.uncheck()
  await page.getByRole('button', { name: /Compare routes/ }).click()
  await expect.poll(() => body?.rest_breaks).toBe(false)
  await expect(page.getByText('No rest stops')).toBeVisible()
})

test('a shared trip reload restores the saved plan without replanning', async ({ page }) => {
  const sent = []
  await page.route(planUrl, route => {
    sent.push(route.request().postDataJSON())
    return route.fulfill({ json: { success: true, data: sample() } })
  })
  const params = new URLSearchParams({ origin: 'New York & Newark', destination: 'Rue de École',
    departure: new Date(Date.now() + 2 * 60 * 60 * 1000).toISOString(), load: '28000', interval: '50', rest_breaks: 'false' })
  await page.goto('/?utm_source=browser-check&' + params)
  await expect(page.locator('.card')).toHaveCount(3)
  expect(sent).toHaveLength(1)
  expect(sent[0]).toMatchObject({ origin: 'New York & Newark', destination: 'Rue de École', load_weight_lb: 28000,
    sampling_interval_miles: 50, rest_breaks: false })
  await expect.poll(() => ['origin', 'origin_label', 'destination', 'destination_label', 'departure', 'load', 'interval', 'rest_breaks']
    .every(key => !new URL(page.url()).searchParams.has(key))).toBe(true)
  expect(new URL(page.url()).searchParams.get('utm_source')).toBe('browser-check')
  await page.reload()
  await expect(page.locator('.card')).toHaveCount(3)
  expect(sent).toHaveLength(1)
})

test('an edited shared trip survives reload without a third plan request', async ({ page }) => {
  const sent = []
  await page.route(planUrl, route => {
    sent.push(route.request().postDataJSON())
    return route.fulfill({ json: { success: true, data: sample() } })
  })
  const params = new URLSearchParams({ origin: 'Denver, CO', destination: 'Kansas City, MO',
    departure: new Date(Date.now() + 2 * 60 * 60 * 1000).toISOString(), load: '28000', interval: '50', rest_breaks: 'true' })
  await page.goto('/?' + params)
  await expect(page.locator('.card')).toHaveCount(3)
  await button(page, 'Edit trip').click()
  await field(page, 'Origin').fill('Reno, NV')
  await button(page, 'Compare routes').click()
  await expect(page.locator('.stops')).toContainText('Reno, NV')
  expect(sent).toHaveLength(2)
  await page.reload()
  await expect(page.locator('.stops')).toContainText('Reno, NV')
  expect(sent).toHaveLength(2)
})

test('an invalid share link opens the form with field errors and does not plan', async ({ page }) => {
  let requests = 0
  await page.route(planUrl, route => { requests++; return route.fulfill({ json: { success: true, data: sample() } }) })
  await page.goto('/?origin=Denver&destination=Kansas+City&departure=2020-01-01T00%3A00%3A00.000Z&load=nope&interval=7&rest_breaks=invalid')
  const form = page.getByRole('dialog')
  await expect(form).toBeVisible()
  await expect(form.getByText('Departure: Choose a future time.')).toBeVisible()
  await expect(form.getByText(/Load weight:/)).toBeVisible()
  await expect(form.getByText(/Sampling interval:/)).toBeVisible()
  await expect(form.getByText(/Rest breaks:/)).toBeVisible()
  await expect(page.getByRole('combobox', { name: 'Origin' })).toHaveValue('Denver')
  await expect(page.getByRole('combobox', { name: 'Destination' })).toHaveValue('Kansas City')
  expect(requests).toBe(0)
})

test('Copy link shares the current trip settings', async ({ page }) => {
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  await button(page, 'Copy link').click()
  const link = await page.evaluate(() => navigator.clipboard.readText())
  const url = new URL(link)
  expect(url.searchParams.get('origin')).toBe('Denver, CO')
  expect(url.searchParams.get('destination')).toBe('Kansas City, MO')
  expect(url.searchParams.has('origin_label')).toBe(false)
  expect(url.searchParams.has('destination_label')).toBe(false)
  expect(url.searchParams.get('load')).toBe('28000')
  expect(url.searchParams.get('interval')).toBe('50')
  expect(url.searchParams.get('rest_breaks')).toBe('true')
  expect(new Date(url.searchParams.get('departure')).toISOString()).toBeTruthy()
  await expect(button(page, 'Copied')).toBeVisible()
  await expect(button(page, 'Copy link')).toBeVisible({ timeout: 3000 })
})

test('Copy link shows a selected read-only fallback without clipboard access', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined }))
  await button(page, 'Copy link').click()
  await expect(page.getByText('Copy this link', { exact: true })).toBeVisible()
  const fallback = page.getByRole('textbox', { name: 'Shareable trip link' })
  await expect(fallback).toHaveAttribute('readonly', '')
  await expect(fallback).toBeFocused()
  expect(await fallback.evaluate(input => input.selectionStart === 0 && input.selectionEnd === input.value.length)).toBe(true)
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {
    configurable: true, value: { writeText: () => Promise.reject(new Error('clipboard denied')) },
  }))
  await button(page, 'Copy link').click()
  await expect(fallback).toBeVisible()
  expect(errors).toEqual([])
})

test('a refresh after a share link restores the trip without planning again', async ({ page }) => {
  let requests = 0
  await page.route(planUrl, route => { requests++; return route.fulfill({ json: { success: true, data: sample() } }) })
  const params = new URLSearchParams({ origin: 'Denver', destination: 'Kansas City',
    departure: new Date(Date.now() + 2 * 3600e3).toISOString(), load: '28000', interval: '50', rest_breaks: 'true' })
  await page.goto('/?' + params)
  await expect(page.locator('.card')).toHaveCount(3)
  await expect.poll(() => new URL(page.url()).search).toBe('')
  await page.reload()
  await expect(page.locator('.card')).toHaveCount(3)
  expect(requests).toBe(1)
})

test('Copy link shows the link to copy by hand when the clipboard is unavailable', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', { value: undefined }))
  await page.reload()
  await button(page, 'Copy link').click()
  await expect(page.getByText('Copy this link', { exact: true })).toBeVisible()
  const field = page.getByRole('textbox', { name: 'Shareable trip link' })
  await expect(field).toHaveValue(/origin=Denver/)
  expect(errors).toEqual([])
})

test('the departure picker asks for minutes, not seconds', async ({ page }) => {
  await button(page, 'Edit trip').click()
  await expect(page.locator('input[type=datetime-local]')).not.toHaveAttribute('step', '0.001')
})

test('a wait warning sits under the recommendation and a chosen rest re-plans the trip', async ({ page }) => {
  const sent = []
  const first = sample()
  const best = first.routes.find(route => route.is_recommended)
  const other = first.routes.find(route => !route.is_recommended)
  const wait = {
    route_id: other.route_id, label: other.label, wait_hours: 3, saves_hours: 4.5,
    departure_datetime: '2026-12-21T21:00:00Z', arrival_eta: '2026-12-22T04:00:00Z',
    max_risk_level: { level: 1, label: 'Moderate' }, severe_miles: 0, high_miles: 0, average_risk: 0.1,
    message: 'unused by the UI',
  }
  const mile = best.checkpoints[2].mile
  const rested = {
    ...first,
    routes: first.routes.map(route => route.route_id !== best.route_id ? route : {
      ...route,
      rest_stops: [{ kind: 'rest', mile, lat: 0, lon: 0, road: 'I-70', planned: true,
        starts: route.checkpoints[2].eta, ends: new Date(Date.parse(route.checkpoints[2].eta) + 36e6).toISOString(),
        duration_hours: 10 }],
    }),
  }
  await page.route(planUrl, async route => {
    sent.push(route.request().postDataJSON())
    const data = sent.length === 1 ? { ...first, wait_option: wait } : rested
    await route.fulfill({ json: { success: true, data, error: null } })
  })
  await button(page, 'Edit trip').click()
  await page.getByRole('button', { name: /Compare routes/ }).click()

  const warning = page.getByRole('note').filter({ hasText: 'could get you there sooner' })
  await expect(warning).toContainText(other.label + ' could get you there sooner.')
  await expect(warning).toContainText('Wait about 3 h')
  await expect(warning.getByRole('button', { name: 'Plan leaving +3 h' })).toBeVisible()

  const schedule = page.getByRole('region', { name: best.label + ' schedule' })
  await schedule.getByText('Schedule', { exact: true }).click()
  await schedule.getByRole('combobox', { name: 'Choose where to rest 10 h' }).selectOption(String(mile))
  await schedule.getByRole('button', { name: 'Rest here' }).click()
  await expect.poll(() => sent[1]?.rest_plan).toEqual({ route_id: best.route_id, rest_miles: [mile] })
  const replanned = page.getByRole('region', { name: best.label + ' schedule' })
  await expect(replanned).toContainText('your choice')
  await expect(replanned.getByRole('button', { name: 'Remove the rest at mile ' + Math.round(mile) })).toBeVisible()
  await expect(page.getByText('· 1 chosen')).toBeVisible()
})
