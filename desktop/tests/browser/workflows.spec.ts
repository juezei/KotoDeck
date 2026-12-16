import { test, expect, type Page } from '@playwright/test'

async function mockBackend(page: Page) {
  const state = { online: true, cancelled: false, imports: 0 }
  await page.route('**/api/**', route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (path.startsWith('/src/')) return route.continue()
    if (!state.online) return route.abort()
    if (path === '/api/tasks/live/cancel' && req.method() === 'POST') state.cancelled = true
    if (path === '/api/projects/open') state.imports++
    const responses: Record<string, unknown> = {
      '/api/auth/handshake': { ok: true, version: 'test', token: 'test' },
      '/api/projects': { projects: [] },
      '/api/projects/scan': { games: [
        { name: 'NewGame', game_dir: 'D:/new', engine: 'renpy' },
        { name: 'OldGame', game_dir: 'D:/old', engine: 'unity', matched: true },
      ] },
      '/api/tasks': { tasks: [
        { id: 'live', status: state.cancelled ? 'cancelled' : 'running', kind: 'translate' },
        { id: 'partial', status: 'done', result: { stages: { mount_error: 'fixture mount error' } } },
      ] },
    }
    return route.fulfill({ json: responses[path] ?? { ok: true } })
  })
  return state
}

test('离线启动后可以重试连接并预览待入库游戏', async ({ page }) => {
  const state = await mockBackend(page)
  state.online = false
  await page.goto('/')
  const retry = page.getByText('重试连接', { exact: true })
  await expect(retry).toBeVisible({ timeout: 15000 })
  state.online = true
  await retry.click()
  await expect(page.getByText(/后端已连接/)).toBeVisible()
  await page.getByText('扫盘入库', { exact: true }).click()
  await page.getByPlaceholder(/存放游戏/).fill('D:/')
  await page.getByText('开始扫描').click()
  await expect(page.getByText('NewGame', { exact: true })).toBeVisible()
  await expect(page.getByText('OldGame', { exact: true })).toBeVisible()
  await expect(page.getByText('入库选中 (1)')).toBeVisible()
  expect(state.imports).toBe(0)
})

test('部分完成展示挂载错误，取消运行任务后刷新状态', async ({ page }) => {
  const state = await mockBackend(page)
  await page.goto('/')
  await page.getByText('任务中心', { exact: true }).first().click()
  await expect(page.getByText('部分完成', { exact: true })).toBeVisible()
  await page.getByText('报错详情').click()
  await expect(page.getByText(/fixture mount error/)).toBeVisible()
  await page.getByText('取消', { exact: true }).click()
  await expect(page.getByText('已取消', { exact: true })).toBeVisible()
  expect(state.cancelled).toBe(true)
})
