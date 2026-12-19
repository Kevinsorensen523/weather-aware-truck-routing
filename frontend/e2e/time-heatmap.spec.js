import { test, expect } from 'playwright/test'
import { sampleTrip } from '../src/sample.js'
import { instant } from '../src/timeZone.js'

const planUrl = '**/api/routes/plan/'
const button = (page, name) => page.getByRole('button', { name, exact: true })

test.beforeEach(async ({ context, page }) => {
  await context.route('https://tile.openstreetmap.org/**', route => route.fulfill({
    contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"/>',
  }))
  await context.route('**/api/**', route => route.abort())
  await page.goto('/')
  await button(page, 'View sample trip').click()
  await expect(page.locator('.card')).toHaveCount(3)
})

test('the form names the US zone and its UTC offset, and the departure is sent in that zone', async ({ page }) => {
  const sent = []
  await page.route(planUrl, route => {
    sent.push(route.request().postDataJSON())
    return route.fulfill({ json: { success: true, data: { ...sampleTrip().plan, sample: false } } })
  })
  await button(page, 'Plan a real trip').click()
  await expect(page.getByText(/US Central Time \(C[DS]T, UTC−[56]\)/)).toBeVisible()
  const departure = page.locator('input[type=datetime-local]')
  const wall = await departure.inputValue()
  await page.getByRole('combobox', { name: 'Origin' }).fill('Denver, CO')
  await page.getByRole('combobox', { name: 'Destination' }).fill('Kansas City, MO')
  await page.getByLabel('Load weight').fill('28000')
  await page.getByLabel('Time zone').selectOption('America/Los_Angeles')
  await expect(page.getByText(/US Pacific Time \(P[DS]T, UTC−[78]\)/)).toBeVisible()
  await expect(departure).toHaveValue(wall)
  await button(page, 'Compare routes').click()
  await expect(page.locator('.card')).toHaveCount(3)
  expect(sent).toHaveLength(1)
  // The typed clock time is read as Pacific: two hours later in UTC than the same time in Central.
  expect(sent[0].departure_datetime).toBe(instant(wall, 'America/Los_Angeles').toISOString())
  expect(Date.parse(sent[0].departure_datetime) - instant(wall, 'America/Chicago').getTime()).toBe(2 * 3600000)
  await expect(page.locator('.params')).toContainText(/P[DS]T/)
})

test('clicking the heatmap shows the risk at the chosen hour and when the truck passes', async ({ page }) => {
  const dot = page.locator('.leaflet-points-pane path.leaflet-interactive').nth(4)
  const box = await dot.boundingBox()
  const popup = page.locator('.glow-popup')
  for (const [dx, dy] of [[0, 14], [14, 0], [0, -14], [-14, 0], [10, 10], [-10, -10]]) {
    await page.mouse.click(box.x + box.width / 2 + dx, box.y + box.height / 2 + dy)
    if (await popup.count()) break
  }
  await expect(popup).toContainText('Glow at +0h')
  await expect(popup).toContainText('When the truck passes')
  await expect(popup).toContainText('Routes are ranked on the weather when the truck passes.')
  await page.getByRole('button', { name: 'Close heatmap point' }).click()
  await expect(popup).toHaveCount(0)
})

test('the selected route lists when to avoid each High or worse stretch', async ({ page }) => {
  await page.getByRole('button', { name: /Route C/ }).first().click()
  const fold = page.locator('details').filter({ hasText: 'When to avoid' })
  await fold.locator('summary').click()
  const items = fold.locator('.avoid li')
  await expect(items.first()).toBeVisible()
  await expect(items.first()).toContainText(/High|Severe/)
  await expect(items.first()).toContainText(/mile/)
  await expect(fold).toContainText(/on this plan/)
})
