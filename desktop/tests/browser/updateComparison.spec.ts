import { expect, test } from '@playwright/test'

test('库卡差集、版本改句、范围估价和 MTool JSON 双向入口', async ({ page }) => {
  await page.setViewportSize({ width: 1152, height: 800 })
  const project = {
    id: 'comparison', name: 'Fallen Brand New World', engine: 'unity', game_dir: 'fixture/game',
    active_installation_id: 'fixture', total_unique: 4, existing_chinese: 2, missing: 2,
    update_added: 1, update_changed: 1, update_removed: 1, has_mtool: true,
    chinese_localization: { has_chinese: true, comparison_state: 'present', manual_source: 'official',
      source: 'unknown', verified: false, manual_evidence: 'fixture' },
  }
  const requests: Array<{ path: string; body: Record<string, unknown> }> = []
  const estimates: Record<string, number> = { missing: 2, full: 4, added: 1, changed: 1 }
  let filled = false
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/**', route => {
    const request = route.request()
    const { pathname: path, searchParams } = new URL(request.url())
    const body = request.postDataJSON() ?? {}
    requests.push({ path, body })
    if (path.endsWith('/entries')) {
      const status = searchParams.get('update_status')
      if (filled && searchParams.get('filter') === 'untranslated') return route.fulfill({ json: { total: 0, items: [] } })
      const entry = status === 'changed'
        ? { src: 'Watch the Prologue', dst: '观看序章', previous_src: 'Prologue', previous_dst: '序章' }
        : { src: status === 'added' ? 'New line' : 'Missing line', dst: '' }
      return route.fulfill({ json: { total: 1, items: [{ ...entry, update_status: status ?? '' }] } })
    }
    if (path.endsWith('/live-override')) {
      filled = true
      return route.fulfill({ json: { dst: body.dst, locked: true } })
    }
    if (path.endsWith('/estimate')) {
      const count = estimates[searchParams.get('translation_scope') ?? '']
      return route.fulfill({ json: { estimated: { missing_lines: count, batches: 1, cost_cny: count / 10 },
        actual: { runs_count: 0, total_cost_cny: 0 } } })
    }
    if (path.endsWith('/import-dict-preview')) {
      return route.fulfill({ json: { preview: {
        path: body.path, preview_token: 'preview', counts: { valid_entries: 1, matched_valid: 1, will_apply: 1 },
        rates: { dict_hit_rate: 100, game_coverage_rate: 75, covered_before: 2, covered_after: 3, extracted_unique_count: 4 },
        items: [{ raw_key: 'Next', src: 'Next', dst: '下一步', will_apply: true, category: 'new' }],
      } } })
    }
    if (path.endsWith('/import-dict')) {
      Object.assign(project, { existing_chinese: 3, missing: 1 })
      return route.fulfill({ json: { project, result: { imported: 1 } } })
    }
    if (path.endsWith('/export-mtool')) {
      return route.fulfill({ json: { result: { out: 'fixture/ManualTransFile.json', total: 3, translated: 3 } } })
    }
    const data: Record<string, unknown> = {
      '/api/auth/handshake': { ok: true, version: 'test', token: 'test' },
      '/api/settings': { settings: { auto_check_update: false } },
      '/api/projects': { projects: [project] },
      '/api/tasks': { tasks: [] },
      '/api/projects/comparison': { project },
    }
    return route.fulfill({ json: data[path] ?? { ok: true } })
  })
  const tab = (name: RegExp) => page.getByRole('tab', { name })
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await page.goto('/')
  const card = page.getByRole('article').filter({ hasText: project.name })
  await expect(card).toContainText('已有中文 2 条 · 更新新增 1 条 · 待补 2 条')
  await expect(card).toContainText('手动标记 官中')
  await card.getByRole('heading').dblclick()
  await tab(/校对工作台/).click()
  await expect(button('待补')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText('Missing line')).toBeVisible()
  await button('更新新增').click()
  await expect(page.getByText('New line')).toBeVisible()
  await button('更新改句').click()
  await expect(page.getByText('旧译文 · 序章')).toBeVisible()
  await page.locator('[data-test="dict-translation"]').dblclick()
  const editor = page.locator('[data-test="dict-translation"]').locator('textarea')
  await expect(editor).toHaveValue('观看序章')
  await editor.press('Escape')
  await button('待补').click()
  await page.getByText('Missing line').waitFor()
  await page.locator('[data-test="dict-translation"]').dblclick()
  await editor.fill('已补译')
  await editor.press('Control+Enter')
  await expect(page.getByText('当前筛选下没有待补条目')).toBeVisible()
  expect(requests.find(r => r.path.endsWith('/live-override'))?.body).toEqual({ src: 'Missing line', dst: '已补译' })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1152)
  await tab(/翻译流水线/).click()
  const scope = page.getByRole('combobox', { name: '翻译范围' })
  await expect(scope).toHaveValue('missing')
  await scope.selectOption('full')
  await expect(page.locator('summary').filter({ hasText: '本次 4 条' })).toContainText('¥0.4000')
  await scope.selectOption('added')
  await expect(button('仅补新增未译')).toBeEnabled()
  await tab(/导出与存档/).click()
  await button('导入 MTool JSON').click()
  await page.getByPlaceholder(/ManualTransFile/).fill('fixture/ManualTransFile.json')
  await button('匹配预览').click()
  await expect(page.getByText('下一步', { exact: true })).toBeVisible()
  await button('仅导入词库').click()
  await expect(page.getByText('已有中文 3 条 · 更新新增 1 条 · 待补 1 条')).toBeVisible()
  await tab(/导出与存档/).click()
  await button('导出 MTool JSON').click()
  await expect(page.getByText(/已导出.*ManualTransFile/)).toBeVisible()
  for (const name of ['import-dict-preview', 'import-dict']) {
    const body = requests.find(item => item.path.endsWith('/' + name))?.body
    expect(body).toMatchObject({ mode: 'fill_blank', reuse_mtool: true })
    expect(body).not.toHaveProperty('pack_only')
  }
  expect(requests.find(item => item.path.endsWith('/export-mtool'))?.body).toEqual({ include_empty: false })
  expect(errors).toEqual([])
})
