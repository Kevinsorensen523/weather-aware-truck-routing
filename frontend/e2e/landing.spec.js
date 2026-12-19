import { test, expect } from 'playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('https://tile.openstreetmap.org/**', route => route.fulfill({
    contentType: 'image/svg+xml',
    body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"/>',
  }))
  await page.route('**/api/**', route => route.abort())
})

test('the first screen invites a real trip instead of showing sample data', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Plan a weather-aware truck trip' })).toBeVisible()
  await expect(page.getByText('Recommended', { exact: true })).toHaveCount(0)
  await expect(page.locator('.sample-note')).toHaveCount(0)
  await page.getByRole('button', { name: 'Plan a trip', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Compare routes', exact: true })).toBeVisible()
})

test('the sample is labelled as illustrative and leads to a real trip', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'View sample trip', exact: true }).click()
  await expect(page.locator('.sample-note')).toContainText('not a live forecast')
  await page.getByRole('button', { name: 'Plan a real trip', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Compare routes', exact: true })).toBeVisible()
})

test('a loader covers the page while it opens, then goes away', async ({ page }) => {
  const html = await (await page.request.get('/')).text()
  expect(html).toContain('id="splash"')
  await page.goto('/')
  await expect(page.locator('#splash')).toHaveCount(0)
})
