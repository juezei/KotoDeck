import { test, expect, type Page } from '@playwright/test'

const project = {
  id: 'charlies-trial', name: 'The Charlie’s Trial', engine: 'renpy', game_dir: 'D:/samples/Charlie',
  active_installation_id: 'inst_charlie', total_lines: 300,
}
const text = "Charlie's parents' house always smelled of reheated coffee and machine oil."
const nextInstallation = 'inst_charlie_next'

async function mockRuntime(page: Page, waitForSwitch?: Promise<void>) {
  const installations = [
    { id: project.active_installation_id, game_dir: project.game_dir, version: '1.0' },
    { id: nextInstallation, game_dir: 'D:/samples/Charlie-next', version: '2.0' },
  ]
  let current = { ...project, installations }
  const requests: Array<{ path: string; body: Record<string, unknown> }> = []
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path.startsWith('/src/')) return route.continue()
    const body = request.postDataJSON() ?? {}
    requests.push({ path, body })
    if (path.endsWith('/installations')) {
      expect(body).toEqual({ action: 'activate', install_id: nextInstallation })
      await waitForSwitch
      current = { ...current, active_installation_id: nextInstallation, game_dir: installations[1].game_dir }
      return route.fulfill({ json: { result: {}, project: current } })
    }
    if (path.endsWith('/runtime-observations')) {
      if (body.installation && body.installation !== current.active_installation_id) {
        return route.fulfill({ status: 409, json: { error: '当前安装已切换，请刷新后重试' } })
      }
      if (body.op === 'estimate') return route.fulfill({ json: {
        estimated: { missing_lines: 1, cost_cny: 0.0137, batches: 1 }, price_label: '参考价',
      } })
      return route.fulfill({ json: {
        installation: current.active_installation_id, total: 1, paused: false, renpy_refresh_available: true,
        loopback_available: false, pending_count: 1, pending_characters: text.length, project: null,
        items: [{ installation: current.active_installation_id, source: 'runtime_missed', region: '', text,
          first: 1798590000, last: 1798590100, count: 1, status: 'untranslated', action: '待译', similar: '', review: false }],
      } })
    }
    const routes: Record<string, unknown> = {
      '/api/auth/handshake': { ok: true, version: 'test', token: 'test' },
      '/api/projects': { projects: [current] },
      '/api/tasks': { tasks: [] },
    }
    return route.fulfill({ json: routes[path] ?? { ok: true } })
  })
  return requests
}

test('workbench and narrow companion can review observations without starting a translation', async ({ page }) => {
  const requests = await mockRuntime(page)
  await page.goto('/')
  await page.getByRole('article').getByRole('heading', { name: project.name }).dblclick()
  await page.getByRole('button', { name: '查看运行期记录' }).click()
  const workbench = page.getByRole('region', { name: '运行期查漏' })
  await expect(workbench.getByText(text)).toBeVisible()
  await page.getByRole('button', { name: '运行期查漏' }).click()
  await expect(workbench).toBeHidden()
  await page.getByRole('button', { name: '运行期查漏' }).click()
  await workbench.getByRole('checkbox', { name: '选中待译' }).check()
  await workbench.getByRole('button', { name: '估算所选费用' }).click()
  await expect(workbench.getByText(/¥0.0137/)).toBeVisible()
  await workbench.getByRole('button', { name: '关闭估价' }).click()
  await page.getByRole('button', { name: '运行期查漏' }).click()
  await expect(workbench).toBeHidden()

  await page.setViewportSize({ width: 360, height: 550 })
  await page.goto('/?mode=overlay')
  await page.getByRole('button', { name: '运行期查漏' }).click()
  const companion = page.getByRole('region', { name: '运行期查漏' })
  await expect(companion.getByText(text)).toBeVisible()
  await expect(companion.getByRole('button', { name: '读取漏翻文件' })).toBeEnabled()
  await expect(companion.getByRole('button', { name: '框选并开始观察 OCR' })).toBeDisabled()
  expect(await companion.evaluate((element) => element.scrollWidth)).toBeLessThanOrEqual(
    await companion.evaluate((element) => element.clientWidth),
  )
  await companion.getByRole('checkbox', { name: '选中待译' }).check()
  await companion.getByRole('button', { name: '估算所选费用' }).click()
  await expect(companion.getByRole('button', { name: '确认提交翻译任务' })).toBeVisible()
  await page.getByRole('button', { name: '单次截屏' }).click()
  await expect(companion).toBeHidden()
  await page.getByRole('button', { name: '运行期查漏' }).click()
  await expect(companion.getByText(text)).toBeVisible()
  await expect(companion.getByRole('checkbox', { name: '选中待译' })).not.toBeChecked()
  await expect(companion.getByRole('button', { name: '确认提交翻译任务' })).toBeHidden()
  expect(requests.filter(({ path }) => path.endsWith('/translate'))).toEqual([])
})

test('changing the active installation closes the old quote before the switch request returns', async ({ page }) => {
  let completeSwitch!: () => void
  const requests = await mockRuntime(page, new Promise<void>((resolve) => { completeSwitch = resolve }))
  await page.goto('/')
  await page.getByRole('article').getByRole('heading', { name: project.name }).dblclick()
  await page.getByRole('button', { name: '查看运行期记录' }).click()
  const observations = page.getByRole('region', { name: '运行期查漏' })
  await observations.getByRole('checkbox', { name: '选中待译' }).check()
  await observations.getByRole('button', { name: '估算所选费用' }).click()
  await expect(observations.getByRole('button', { name: '确认提交翻译任务' })).toBeVisible()

  const switcher = page.getByRole('combobox', { name: '切换版本' })
  const entry = page.getByRole('button', { name: '运行期查漏' })
  try {
    await switcher.selectOption(nextInstallation)
    await expect(observations).toHaveCount(0)
    await expect(entry).toBeDisabled()
    expect(requests.filter(({ path }) => path.endsWith('/translate'))).toHaveLength(0)
  } finally {
    completeSwitch()
  }

  await expect(entry).toBeEnabled()
  await entry.click()
  await expect(observations.getByText(text)).toBeVisible()
  await expect(observations.getByRole('checkbox', { name: '选中待译' })).not.toBeChecked()
  await expect(observations.getByRole('button', { name: '确认提交翻译任务' })).toHaveCount(0)
  expect(requests.filter(({ body }) => body.op === 'list').at(-1)?.body.installation).toBe(nextInstallation)
  expect(requests.filter(({ path }) => path.endsWith('/translate'))).toHaveLength(0)
})
