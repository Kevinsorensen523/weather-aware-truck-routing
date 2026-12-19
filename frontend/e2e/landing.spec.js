import { test, expect } from 'playwright/test'

test.beforeEach(async ({ context, page }) => {
  await context.route('https://tile.openstreetmap.org/**', route => route.fulfill({
    contentType: 'image/svg+xml',
    body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"/>',
  }))
  await context.route('**/api/**', route => route.abort())
})

test('the first screen invites a real trip instead of showing sample data', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Plan a weather-aware truck trip' })).toBeVisible()
  await expect(page.locator('.card').getByText('Recommended', { exact: true })).toHaveCount(0)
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

test('a refresh keeps the trip on screen instead of the first screen', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'View sample trip', exact: true }).click()
  await expect(page.locator('.card')).toHaveCount(3)
  await page.reload()
  await expect(page.locator('.card')).toHaveCount(3)
  await expect(page.locator('.sample-note')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Plan a weather-aware truck trip' })).toHaveCount(0)
})

test('a new tab still opens on the first screen', async ({ page, context }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'View sample trip', exact: true }).click()
  const fresh = await context.newPage()
  await fresh.goto('/')
  await expect(fresh.getByRole('heading', { name: 'Plan a weather-aware truck trip' })).toBeVisible()
})

test('a loader covers the page while it opens, then goes away', async ({ page }) => {
  const html = await (await page.request.get('/')).text()
  expect(html).toContain('id="splash"')
  await page.goto('/')
  await expect(page.locator('#splash')).toHaveCount(0)
})

test('location fields offer popular hubs and recent places before typing', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Plan a trip', exact: true }).click()
  const origin = page.getByRole('combobox', { name: 'Origin' })
  await origin.click()
  const originList = page.getByRole('listbox', { name: 'Origin suggestions' })
  await expect(originList).toContainText('Popular truck hubs')
  await originList.getByRole('option', { name: /Sacramento/ }).click()
  await expect(origin).toHaveValue('Sacramento, California, United States')

  const destination = page.getByRole('combobox', { name: 'Destination' })
  await destination.click()
  const list = page.getByRole('listbox', { name: 'Destination suggestions' })
  // The place just chosen is offered first as a recent place.
  await expect(list.getByRole('option').first()).toContainText('Sacramento')
  await expect(list).toContainText('Recent')
  await destination.fill('wy')
  await expect(list.getByRole('option')).toHaveCount(2)
  await destination.press('ArrowDown')
  await destination.press('Enter')
  await expect(destination).toHaveValue('Cheyenne, Wyoming, United States')
})
