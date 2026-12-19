import { test, expect } from 'playwright/test'

test.beforeEach(async ({ context, page }) => {
  await context.route('https://tile.openstreetmap.org/**', route => route.fulfill({
    contentType: 'image/svg+xml',
    body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"/>',
  }))
  await context.route('**/api/**', route => route.abort())
  await page.goto('/')
  await page.getByRole('button', { name: 'View sample trip', exact: true }).click()
  await expect(page.locator('.card').getByText('Recommended', { exact: true })).toBeVisible()
})

test('the truck follows the forecast hour on the selected route', async ({ page }) => {
  const truck = page.locator('.truck-marker')
  const label = page.locator('.truck-label')
  await expect(truck).toHaveCount(1)
  await expect(label).toHaveCount(0)
  const start = await truck.boundingBox()

  const slider = page.getByRole('slider', { name: 'Forecast hour' })
  await slider.focus()
  for (let i = 0; i < 4; i++) await slider.press('ArrowRight')
  await expect(label).toHaveText(/^Route A · \+4h · mile \d+ · I-70$/)
  const moved = await truck.boundingBox()
  expect(Math.abs(moved.x - start.x) + Math.abs(moved.y - start.y)).toBeGreaterThan(20)

  await page.getByRole('button', { name: /Route C/ }).click()
  await expect(label).toHaveText(/^Route C · \+4h · mile \d+/)
  // Route C drives 13.5 h, so it takes a 10-h rest after 11 h of driving (8 h + 30-min break + 3 h).
  for (let i = 0; i < 10; i++) await slider.press('ArrowRight')
  await expect(label).toHaveText(/^Route C · 10-h rest · mile \d+$/)
  await expect(page.locator('.stop-marker')).toHaveCount(2)
  await slider.press('End')
  await expect(label).toHaveText('Route C · arrived')
})

test('the app exposes its icons and manifest', async ({ page }) => {
  for (const [rel, href] of [['icon', '/favicon.svg'], ['apple-touch-icon', '/apple-touch-icon.png'], ['manifest', '/manifest.webmanifest']]) {
    await expect(page.locator(`link[rel="${rel}"][href="${href}"]`)).toHaveCount(1)
    expect((await page.request.get(href)).ok()).toBe(true)
  }
  const manifest = await (await page.request.get('/manifest.webmanifest')).json()
  expect(manifest.short_name).toBe('Skyhaul')
  expect(manifest.icons.map(icon => icon.sizes)).toEqual(expect.arrayContaining(['192x192', '512x512']))
})

test('the truck glides between forecast hours instead of jumping', async ({ page }) => {
  const truck = page.locator('.truck-marker')
  const slider = page.getByRole('slider', { name: 'Forecast hour' })
  const start = await truck.boundingBox()
  await slider.fill('6')
  // Shortly after the change the truck is on its way, not yet at the +6h position.
  await page.waitForTimeout(120)
  const between = await truck.boundingBox()
  await expect(page.locator('.truck-label')).toHaveText(/\+6h/)
  const end = await truck.boundingBox()
  const travelled = Math.hypot(end.x - start.x, end.y - start.y)
  const partial = Math.hypot(between.x - start.x, between.y - start.y)
  expect(partial).toBeGreaterThan(0)
  expect(partial).toBeLessThan(travelled)
  // The road already driven is greyed, so the glow there is not read as risk ahead.
  await expect(page.locator('path.passed-route')).toHaveAttribute('d', /M.+L/)
  await slider.fill('0')
  await expect(page.locator('path.passed-route')).not.toHaveAttribute('d', /L/)
})

test('the header shows the deployed version from the health check', async ({ page }) => {
  await page.route('**/api/health/', route => route.fulfill({
    json: { success: true, data: { status: 'ok', version: '1.2.0', commit: 'abc1234' }, error: null },
  }))
  await page.reload()
  await expect(page.locator('.brand .version')).toHaveText('v1.2.0 · abc1234')
})

test('the legend explains the rest-stop pills', async ({ page }) => {
  const legend = page.locator('.legend')
  await expect(legend.locator('.legend-stop')).toHaveText(['30mBreak', '10hRest'])
  await expect(legend.locator('.legend-stop').first()).toHaveAttribute('title', /30-minute break after 8 hours/)
})

test('follow mode keeps the truck centred and shows what comes next', async ({ page }) => {
  const slider = page.getByRole('slider', { name: 'Forecast hour' })
  const follow = page.getByRole('button', { name: 'Follow truck', exact: true })
  await follow.click()
  await expect(follow).toHaveAttribute('aria-pressed', 'true')
  const panel = page.getByRole('region', { name: 'Driver view' })
  await expect(panel).toContainText('Next checkpoint')
  await expect(panel).toContainText('Destination')
  await expect(panel).toContainText('not live GPS')
  await slider.fill('5')
  await expect(panel).toContainText('+5h')
  await expect(page.locator('.truck-label')).toHaveText(/\+5h/)
  // The truck stays near the middle of the map while it moves.
  const map = await page.locator('.map').boundingBox()
  const truck = await page.locator('.truck-marker').boundingBox()
  const dx = Math.abs(truck.x + truck.width / 2 - (map.x + map.width / 2))
  const dy = Math.abs(truck.y + truck.height / 2 - (map.y + map.height / 2))
  expect(dx).toBeLessThan(40)
  expect(dy).toBeLessThan(40)
  // Route A's 30-minute break (after 8 h of driving) is still ahead at +5h.
  await expect(panel).toContainText('30-min break in')
  await slider.fill('14')
  await expect(panel).toContainText('Arrived')
  await page.getByRole('button', { name: 'Stop following the truck' }).click()
  await expect(panel).toHaveCount(0)
  await expect(follow).toHaveAttribute('aria-pressed', 'false')
})

test('comparison shows every route and selects an alternative', async ({ page }) => {
  await page.locator('.route-comparison summary').click()
  const comparison = page.getByRole('region', { name: 'Route comparison', exact: true })
  await expect(comparison.getByRole('columnheader')).toHaveCount(4)
  await expect(comparison.getByRole('rowheader')).toHaveText([
    'Travel time', 'Distance', 'No Travel', 'Severe', 'High', 'Average risk', 'Unknown weather',
  ])
  const choice = comparison.getByRole('button', { name: 'Route B', exact: true })
  await choice.click()
  await expect(choice).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.card.selected')).toContainText('Route B')
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('follow mode shows the next hazardous checkpoint and opens its forecast', async ({ page }) => {
  await page.locator('.route-button').filter({ hasText: 'Route B' }).click()
  await page.getByRole('button', { name: 'Follow truck', exact: true }).click()
  const hazard = page.getByRole('region', { name: 'Upcoming weather risk' })
  await expect(hazard).toBeVisible()
  await expect(hazard).toContainText('ahead')
  await expect(hazard).toContainText('ETA')
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await hazard.getByRole('button', { name: 'View checkpoint', exact: true }).click()
  await expect(page.locator('.point-popup')).toBeVisible()
  await page.getByRole('button', { name: 'Close checkpoint' }).click()
  await page.getByRole('slider', { name: 'Forecast hour' }).fill('14')
  await expect(hazard).toHaveCount(0)
})

test('playback is slow by default and the speed button speeds it up', async ({ page }) => {
  const speed = page.getByRole('button', { name: /Playback speed/ })
  await expect(speed).toHaveText('1×')
  for (const label of ['2×', '4×', '8×', '1×']) {
    await speed.click()
    await expect(speed).toHaveText(label)
  }
})
