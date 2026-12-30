import { expect, test, type Page } from '@playwright/test'

const real = process.env.KOTODECK_SCRIPT_BROWSER_REAL === '1'
const projectId = real ? 'cultivator-readonly' : 'scene-demo'
const makeScene = (file: string, index: number, event_id: number, total: number) => ({
  file, index, event_id, total, page: 0, translated: 0, qa_count: 0,
  id: file + '::ev' + event_id + '_p0', label: 'ev' + event_id + '_p0',
})
const map = makeScene('Map002.json', 0, 1, 18)
const long = makeScene('Map727.json', 1, 73, 247)
const options = makeScene('Map805.json', 2, 9, 5)

async function backend(page: Page) {
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (path === '/api/library/auto-fill-covers' || path === '/api/library/translate-titles') {
      return route.fulfill({ json: {} })
    }
    if (real) return route.continue()
    if (path.startsWith('/src/')) return route.continue()
    const base = '/api/projects/' + projectId
    const project = { id: projectId, name: 'カルティベーター', engine: 'rpgmaker', total_unique: 50651, total_lines: 50651 }
    if (path === base + '/scenes') {
      const q = url.searchParams.get('q') || ''
      const scenes = [map, long, options].filter(scene => scene.id.includes(q))
      return route.fulfill({ json: { page: 1, total: scenes.length, scenes,
        speakers: [{ id: 'actor_1', label: 'アルロ', count: 12278 }] } })
    }
    if (path === base + '/scene-entries') {
      const p = url.searchParams
      const pageNumber = Number(p.get('page'))
      const actor = p.get('speaker_id') === 'actor_1'
      const scene = actor ? map : [map, long, options][Number(p.get('scene_index'))]
      const rows = Array.from({ length: scene.total }, (_, index) => ({
        index, id: scene.id + ':' + index, file: scene.file, position: index, sequence: index + 1,
        src: '原文 ' + index, dst: '', prev_src: index ? '上一句 ' + index : '', next_src: '下一句 ' + index,
        kind: scene === options && index < 2 ? 'choice' : 'dialogue', origin: 'static',
        display_group: scene === options && index < 2 ? 'choice:10' : null,
        speaker: 'アルロ', speaker_id: 'actor_1', scene: actor ? scene : undefined,
      }))
      const items = actor ? rows.slice(0, 7) : rows.slice((pageNumber - 1) * 50, pageNumber * 50)
      const located = rows.find(row => row.id === p.get('position_id'))
      return route.fulfill({ json: { scene: actor ? null : scene, items, total: actor ? 7 : rows.length,
        page: pageNumber, pages: Math.ceil(rows.length / 50), located_index: located?.index } })
    }
    const responses: Record<string, unknown> = {
      '/api/auth/handshake': { ok: true, version: 'test', token: 'test' },
      '/api/ping': { ok: true },
      '/api/projects': { projects: [project] },
      '/api/settings': { settings: { auto_check_update: false } },
      [base]: { project },
      [base + '/entries']: { items: [], files: [], total: 0 },
    }
    return route.fulfill({ json: responses[path] ?? { ok: true } })
  })
}

test('剧本目录、人物组合筛选与定位、前后句开关和长页上限', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 880 })
  await backend(page)
  await page.goto('/')
  await page.getByRole('article').filter({ hasText: 'カルティベーター' }).first().dblclick()
  await page.getByText('3. 校对工作台', { exact: true }).click()
  await page.getByRole('button', { name: '场景上下文' }).click()

  const tree = page.getByRole('navigation', { name: '剧本目录' })
  const scene = page.getByRole('navigation', { name: '场景位置' })
  const rows = page.getByTestId('script-position')
  const search = page.getByPlaceholder('筛选场景名或文件（回车）')
  async function findScene(q: string) {
    await search.fill(q)
    await search.press('Enter')
  }

  await findScene('Map002.json')
  await expect(tree.getByText('Map002.json', { exact: true })).toBeVisible()
  await expect(tree.getByText(/事件 1/)).toBeVisible()
  await expect(tree.getByRole('button', { name: /第 1 页/ })).toBeVisible()
  await expect(scene).toContainText(/Map002\.json.*事件 1.*第 1 页/)
  await expect(rows).toHaveCount(18)
  await expect(page.getByText(/上句 · /)).toHaveCount(0)
  await page.getByText('筛选', { exact: true }).click()
  await page.getByLabel('显示前后句').check()
  await expect(page.getByText(/上句 · /).first()).toBeVisible()
  await page.getByLabel('显示前后句').uncheck()
  await page.getByLabel('人物', { exact: true }).selectOption('actor_1')
  await page.getByLabel('类型', { exact: true }).selectOption('dialogue')
  await page.getByLabel('来源', { exact: true }).selectOption('static')
  await page.getByLabel('翻译状态').selectOption('untranslated')
  const filterStart = performance.now()
  await page.getByRole('button', { name: '应用', exact: true }).click()
  await expect(scene).toContainText('人物台词 · 7 处')
  await expect(rows).toHaveCount(7)
  const filterMs = performance.now() - filterStart
  const id = (await rows.last().getAttribute('data-entry-id'))!
  const jumpStart = performance.now()
  await rows.last().getByRole('button', { name: '跳回场景' }).click()
  await expect(scene).toContainText(/Map002\.json.*事件 1.*第 1 页/)
  await expect(page.locator('[data-entry-id=' + JSON.stringify(id) + ']')).toBeFocused()
  const jumpMs = performance.now() - jumpStart

  await findScene('Map805.json::ev9_p0')
  await expect(scene).toContainText('Map805.json')
  const choices = page.getByTestId('script-page').getByRole('article').filter({ has: page.getByText('选项', { exact: true }) })
  await expect(choices).toHaveCount(1)
  await expect(choices.getByTestId('script-position')).toHaveCount(2)

  const longStart = performance.now()
  await findScene('Map727.json::ev73_p0')
  await expect(scene).toContainText('Map727.json')
  await expect(rows).toHaveCount(50)
  const longMs = performance.now() - longStart
  const pagination = page.getByRole('navigation', { name: '剧本分页' })
  for (let i = 2; i <= 5; i++) {
    await pagination.getByRole('button', { name: '下一页' }).click()
    await expect(pagination).toContainText(i + ' / 5')
    expect(await rows.count()).toBeLessThanOrEqual(50)
  }
  await expect(rows).toHaveCount(47)
  await page.setViewportSize({ width: 760, height: 880 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(760)
  if (real) console.log('Scene reader UI (ms): filters=%d, jump=%d, long=%d', Math.round(filterMs), Math.round(jumpMs), Math.round(longMs))
})
