import { expect, test } from '@playwright/test'

// The three display names are from finding #171. Installation paths are isolated placeholders.
const cards = [
  { id: 'scarlet-041', name: '猩红法则 v0.4.1', version: '0.4.1' },
  { id: 'scarlet-040', name: '猩红法则 v0.4.0', version: '0.4.0' },
  { id: 'scarlet-original', name: 'Scarlet Law', version: '' },
].map(card => ({ ...card, engine: 'renpy', game_dir: 'D:/sample/' + card.id }))
const [primary, ...sources] = cards
const row = (card: typeof primary) => ({
  id: card.id, name: card.name, installations: [{ path: card.game_dir, version: card.version }], ids: {},
})

test('Scarlet Law 三张卡可核对归并、打开原工作台并取消归并', async ({ page }) => {
  let grouped = false
  await page.route('**/api/**', async route => {
    const request = route.request()
    switch (new URL(request.url()).pathname) {
      case '/api/auth/handshake':
        return route.fulfill({ json: { ok: true, token: 'test', version: 'test' } })
      case '/api/projects':
        return route.fulfill({ json: { projects: cards.map(card => ({ ...card, work_group_id: grouped ? primary.id : '' })) } })
      case '/api/library/work-groups': {
        const payload = request.postDataJSON()
        expect(payload.primary_id).toBe(primary.id)
        if (payload.action === 'apply') {
          expect(payload).toMatchObject({ source_ids: sources.map(card => card.id), token: 'checked' })
          grouped = true
          return route.fulfill({ json: { linked: true } })
        }
        if (payload.action === 'unlink') {
          grouped = false
          return route.fulfill({ json: { linked: false } })
        }
        return route.fulfill({ json: {
          primary: row(primary), members: (grouped ? cards : [primary]).map(row), conflicts: [],
          candidates: grouped ? [] : sources.map(card => ({ ...row(card), evidence: '命中历史 Scarlet Law 中英文作品名', conflicts: [] })),
          token: payload.source_ids.length ? 'checked' : 'empty-selection',
        } })
      }
      default:
        return route.fulfill({ json: { ok: true } })
    }
  })

  await page.goto('/')
  await expect(page.locator('article')).toHaveCount(3)
  await page.getByRole('button', { name: '更多操作' }).click()
  await page.getByRole('button', { name: '归并同作品卡片' }).click()
  const dialog = page.getByRole('dialog', { name: '归并同作品卡片' })
  await dialog.getByRole('combobox', { name: '主卡' }).selectOption(primary.id)
  await dialog.getByRole('checkbox').nth(0).check()
  await dialog.getByRole('checkbox').nth(1).check()
  await dialog.getByRole('button', { name: '核对所选' }).click()
  await dialog.getByRole('button', { name: '确认归并 2 张卡' }).click()
  await expect(dialog.getByRole('button', { name: 'Scarlet Law · 打开工作台' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Scarlet Law · 打开工作台' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('tab', { name: '校对工作台' })).toBeVisible()
  await page.getByTitle('返回游戏库首页').click()
  await expect(page.locator('article')).toHaveCount(1)
  await page.getByRole('button', { name: '查看归并安装' }).click()
  await dialog.getByRole('button', { name: '取消归并' }).click()
  await expect(dialog.getByRole('status')).toHaveText('已取消归并')
  await dialog.getByRole('button', { name: '关闭归并' }).click()
  await expect(page.locator('article')).toHaveCount(3)
})
