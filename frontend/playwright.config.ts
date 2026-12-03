import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  timeout: 90_000,
  use: {
    baseURL: 'http://127.0.0.1:5189',
    acceptDownloads: true,
    actionTimeout: 10_000,
    launchOptions: { executablePath: process.env.RADAR_TEST_CHROMIUM },
  },
})
