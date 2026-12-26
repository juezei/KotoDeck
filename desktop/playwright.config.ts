import { defineConfig } from '@playwright/test'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const baseURL = 'http://127.0.0.1:15420'
export default defineConfig({
  testDir: './tests/browser',
  timeout: 60000,
  outputDir: join(process.env.PI_SCRATCH_DIR || tmpdir(), 'kotodeck-ui-' + process.pid),
  use: { baseURL, channel: process.env.KOTODECK_BROWSER || 'msedge' },
  webServer: {
    command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 15420 --strictPort --configLoader runner',
    url: baseURL,
  },
})
