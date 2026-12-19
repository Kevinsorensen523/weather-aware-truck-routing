import { defineConfig } from 'playwright/test'

const baseURL = 'http://127.0.0.1:4197'
export default defineConfig({
  testDir: './e2e',
  forbidOnly: !!process.env.CI,
  use: {
    baseURL,
    viewport: { width: 1360, height: 860 },
    reducedMotion: 'reduce',
    trace: 'retain-on-failure',
  },
  webServer: {
    command: 'npm run dev -- --host 127.0.0.1 --port 4197 --strictPort',
    url: baseURL,
  },
})
