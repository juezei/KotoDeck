// @vitest-environment jsdom
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { expect, test, vi } from 'vitest'

// 只允许访问本用例创建的随机端口。保留 setup.ts 对自动补全及其他请求的隔离。
const realFetch = globalThis.fetch
const serve = `
import json, os, sys, tempfile, threading
from http.server import ThreadingHTTPServer
with tempfile.TemporaryDirectory() as root:
    os.environ["KOTODECK_PROJECTS_DIR"] = os.path.join(root, "projects")
    from server.app import Handler
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        print(json.dumps([root, server.server_port]), flush=True)
        sys.stdin.read()
        server.shutdown()
`

function installation(root: string, folder: string) {
  const path = join(root, folder, '[RJ100001] Moon')
  mkdirSync(join(path, 'game'), { recursive: true })
  writeFileSync(join(path, 'game', 'options.rpy'), 'define config.name = "Moon"')
  return path
}

test('从扫盘到提交重新检查编号归属，批量和单开均须显式选择目标', async () => {
  const python = process.env.KOTODECK_PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
  const server = spawn(python, ['-c', serve], { cwd: resolve('..'), stdio: ['pipe', 'pipe', 'inherit'] })
  const stopped = once(server, 'exit')
  const lines = createInterface({ input: server.stdout })
  try {
    const { value: message } = await lines[Symbol.asyncIterator]().next()
    if (!message) throw new Error('隔离测试后端启动失败')
    const [root, port] = JSON.parse(message)
    const origin = 'http://127.0.0.1:' + port
    const blocked = globalThis.fetch
    vi.stubEnv('VITE_API_BASE', origin)
    vi.stubGlobal('fetch', (url: string, init?: RequestInit) => {
      const { origin: host, pathname } = new URL(url)
      if (pathname.endsWith('/metadata-search')) {
        expect(JSON.parse(String(init?.body)).sources).toEqual(['local'])
      }
      if (host === origin && (pathname.startsWith('/api/projects') ||
          pathname === '/api/library/batch-open' || pathname === '/api/auth/handshake')) {
        // Node fetch 与 jsdom 的 AbortSignal 分属不同运行环境。
        return realFetch(url, { ...init, signal: undefined })
      }
      return blocked(url, init)
    })
    setActivePinia(createPinia())
    const { openProject, fetchProjects } = await import('@/api/projects')
    const { default: ScanModal } = await import('@/components/ScanModal.vue')
    const { default: VersionMatchModal } = await import('@/components/VersionMatchModal.vue')
    const first = await openProject({ game_dir: installation(root, 'A') })
    const pending = installation(root, 'C')
    const scan = mount(ScanModal)
    const button = (text: string) => scan.findAll('button').find(b => b.text().includes(text))!
    await scan.get('input[type="text"]').setValue(dirname(pending))
    await button('开始扫描').trigger('click')
    await vi.waitFor(() => expect(scan.text()).toContain('疑似关联（需确认）'))
    const second = await openProject({ game_dir: installation(root, 'B'), force_new: true })
    await button('入库选中').trigger('click')
    await vi.waitFor(() => expect(scan.findAll('input[type="radio"]')).toHaveLength(2))
    expect(button('确认并完成入库').attributes('disabled')).toBeDefined()
    expect(scan.text()).toContain(second.project!.id)
    await scan.get('input[value="' + second.project!.id + '"]').setValue()
    await button('确认并完成入库').trigger('click')
    await vi.waitFor(() => expect(scan.emitted('close')).toBeTruthy())
    scan.unmount()

    const pickedPath = installation(root, 'D')
    const res = await openProject({ game_dir: pickedPath })
    expect(res.need_confirm).toBe(true)
    expect(res.candidate_projects?.map(row => row.candidate_revision)).toEqual([expect.any(String), expect.any(String)])
    const single = mount(VersionMatchModal, {
      props: { context: { pickedPath, matchedProject: res.matched_project, candidates: res.candidate_projects } },
    })
    const merge = single.findAll('button').find(b => b.text().includes('归入同作品'))!
    expect(merge.attributes('disabled')).toBeDefined()
    await single.get('input[value="' + first.project!.id + '"]').setValue()
    await merge.trigger('click')
    await vi.waitFor(() => expect(single.emitted('close')).toBeTruthy())
    single.unmount()
    const { projects } = await fetchProjects()
    expect(projects).toHaveLength(2)
    expect(projects.find(p => p.id === first.project!.id)?.game_dir).toBe(pickedPath)
    expect(projects.find(p => p.id === second.project!.id)?.game_dir).toBe(pending)

    const { apiRequest } = await import('@/api/client')
    await apiRequest('/api/projects/' + first.project!.id + '/update-meta', {
      method: 'POST', body: JSON.stringify({ developer: 'Circle A' }),
    })
    await apiRequest('/api/projects/' + first.project!.id + '/update-meta', {
      method: 'POST', body: JSON.stringify({ rj_code: 'RJ100001' }),
    })
    const { default: gallery } = await import('@/views/detail/CoverScrapeGallery.vue')
    const { default: lookup } = await import('@/components/ProjectMetadataLookup.vue')
    for (const component of [gallery, lookup]) {
      const view = mount(component, { props: { project: first.project! } })
      await view.get('input[type="checkbox"]').setValue(false)
      for (const source of view.findAll('button')) {
        if (/^(月幕|Bangumi|Steam|DLsite|VNDB|Booth|itch)/.test(source.text())) await source.trigger('click')
      }
      await view.get('input[type="text"]').trigger('keydown.enter')
      await vi.waitFor(() => expect(view.text()).toContain('待确认'))
      expect(view.text()).not.toContain('★ 最佳匹配')
      view.unmount()
    }
  } finally {
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
    server.stdin.end()
    lines.close()
    expect((await stopped)[0]).toBe(0)
  }
}, 15000)
