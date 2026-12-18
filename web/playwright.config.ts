import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  use: {
    baseURL: 'http://127.0.0.1:18750',
    browserName: 'chromium',
    screenshot: 'only-on-failure',
  },
  webServer: {
    command: 'uv run --locked python tests/browser_controller.py',
    cwd: '..',
    url: 'http://127.0.0.1:18750/health',
    reuseExistingServer: false,
  },
})
