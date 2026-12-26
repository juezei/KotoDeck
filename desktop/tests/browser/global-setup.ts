import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build, preview, type PreviewServer } from 'vite'

export default async function globalSetup() {
  // Windows 沙盒可能拒绝 Playwright 的 taskkill /T，直接在 runner 内管理服务。
  const outDir = await mkdtemp(join(process.env.PI_SCRATCH_DIR || tmpdir(), 'kotodeck-e2e-'))
  const options = {
    root: fileURLToPath(new URL('../../', import.meta.url)),
    configLoader: 'runner',
    logLevel: 'warn',
    build: { outDir, emptyOutDir: false },
  } as const
  let server: PreviewServer | undefined
  async function cleanup() {
    try {
      await server?.close()
    } finally {
      await rm(outDir, { recursive: true, force: true })
    }
  }

  try {
    // 预览独立构建，避开开发服务器冷启动时 esbuild 对上级目录的扫描。
    await build(options)
    server = await preview({
      ...options,
      preview: { host: '127.0.0.1', port: 0, strictPort: true },
    })
    const url = server.resolvedUrls?.local[0]
    if (!url) throw new Error('Vite 未返回本地预览地址')
    process.env.PLAYWRIGHT_TEST_BASE_URL = url
    return cleanup
  } catch (error) {
    await cleanup()
    throw error
  }
}
