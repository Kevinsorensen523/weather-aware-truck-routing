import { test, expect } from 'playwright/test'

const report = {
  all_passed: true,
  sections: [
    { id: 'recommendation', title: 'Route recommendation order', cases: [{
      name: '1. Fewest Severe miles wins, even with more High miles and a longer trip', passed: true,
      input: { routes: [] }, expected: { recommended: 'A', decided_by: 'severe_miles' },
      actual: { recommended: 'A', decided_by: 'severe_miles', ranking: ['A', 'B'] },
    }] },
    { id: 'load', title: 'Load rules', cases: [{
      name: '45–54 mph + >30,000 lb → No Travel', passed: true,
      input: { wind_mph: 50, load_lb: 30001 }, expected: { level: 'No Travel' }, actual: { level: 'No Travel' },
    }] },
  ],
}

test.beforeEach(async ({ context, page }) => {
  await context.route('https://tile.openstreetmap.org/**', route => route.fulfill({
    contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"/>',
  }))
  await context.route('**/api/**', route => route.abort())
  await context.route('**/api/rules/check/', route => route.fulfill({ json: { success: true, data: report } }))
})

test('the risk guide runs the brief rules on the backend and shows each result', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Risk guide' }).click()
  await page.getByRole('button', { name: 'Run rules check' }).click()
  await expect(page.getByText('All 2 checks pass')).toBeVisible()
  const rules = page.locator('.rules-check')
  await expect(rules.getByText('Fewest Severe miles wins, even with more High miles')).toBeVisible()
  await expect(rules.getByText('Route A · decided by Fewest Severe miles')).toBeVisible()
  await rules.getByText('Load rules', { exact: true }).click()
  await expect(rules.getByText('45–54 mph + >30,000 lb → No Travel')).toBeVisible()
})

test('the rules check reports when the backend is unavailable', async ({ page }) => {
  await page.route('**/api/rules/check/', route => route.fulfill({ status: 502, json: {} }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Risk guide' }).click()
  await page.getByRole('button', { name: 'Run rules check' }).click()
  await expect(page.getByRole('alert')).toContainText('Rules check unavailable')
})
