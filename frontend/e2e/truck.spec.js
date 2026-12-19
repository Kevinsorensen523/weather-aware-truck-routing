import { test, expect } from 'playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('https://tile.openstreetmap.org/**', route => route.fulfill({
    contentType: 'image/svg+xml',
    body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"/>',
  }))
  await page.route('**/api/**', route => route.abort())
  await page.goto('/')
  await expect(page.getByText('Recommended', { exact: true })).toBeVisible()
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
  await expect(label).toHaveText('Route A · +4h')
  const moved = await truck.boundingBox()
  expect(Math.abs(moved.x - start.x) + Math.abs(moved.y - start.y)).toBeGreaterThan(20)

  await page.getByRole('button', { name: /Route C/ }).click()
  await expect(label).toHaveText('Route C · +4h')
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
