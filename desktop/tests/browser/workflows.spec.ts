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

test('回收站支持按真实样本原名搜索，恢复冲突可核对并保留两份', async ({ page }) => {
  const project = {
    id: 'PC_My_Bully_is_My_Lover_8d7fef', name: 'My Bully is My Lover', title_zh: '我的女友是恶霸',
    game_dir: 'D:/Telegram Desktop/My Bully is My Lover/【PC】My Bully is My Lover',
    engine: 'renpy', total_lines: 34849,
  }
  let restored = false
  await mockBackend(page)
  await page.route('**/api/projects**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/projects') return route.fulfill({ json: { projects: restored ? [project] : [] } })
    if (path === '/api/projects/trash') return route.fulfill({ json: { projects: restored ? [] : [{ ...project, trashed_at: 1798560300 }] } })
    if (path.endsWith('/restore')) {
      if (route.request().postDataJSON()?.confirm_similar) {
        restored = true
        return route.fulfill({ json: { project } })
      }
      return route.fulfill({ status: 409, json: {
        code: 'restore_similar_conflict', error: '请核对同一作品的其他安装',
        conflicting_projects: [{ id: 'other', name: 'My Bully v2.4', game_dir: 'D:/Games/My Bully v2.4' }],
      } })
    }
    return route.fallback()
  })
  await page.goto('/')
  await expect(page.getByText(/后端已连接/)).toBeVisible()
  await page.getByRole('button', { name: '更多操作' }).click()
  await page.getByRole('button', { name: '回收站' }).click()
  const dialog = page.getByRole('dialog', { name: '回收站' })
  const search = dialog.getByRole('textbox', { name: '搜索回收站' })
  await search.fill('不存在的名称')
  await expect(dialog.getByText('没有符合搜索条件的项目')).toBeVisible()
  await search.fill('My Bully is My Lover')
  await expect(dialog.getByText(project.game_dir, { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: /恢复 我的女友是恶霸/ }).click()
  await expect(dialog.getByRole('alert')).toHaveText('请核对同一作品的其他安装')
  await dialog.getByRole('button', { name: '保留两份并恢复' }).click()
  await expect(dialog.getByText('回收站是空的')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(page.getByRole('img', { name: project.title_zh }).first()).toBeVisible()
})
