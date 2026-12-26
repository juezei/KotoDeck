import { defineConfig } from '@playwright/test'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

export default defineConfig({
  testDir: './tests/browser',
  globalSetup: './tests/browser/global-setup.ts',
  timeout: 60000,
  outputDir: join(process.env.PI_SCRATCH_DIR || tmpdir(), 'kotodeck-ui-' + process.pid),
  use: { channel: process.env.KOTODECK_BROWSER || 'msedge' },
})
