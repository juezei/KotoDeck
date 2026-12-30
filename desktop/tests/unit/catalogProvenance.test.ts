// @vitest-environment jsdom
import { expect, test } from 'vitest'
import { mount } from '@vue/test-utils'
import type { ScrapeCandidate } from '@/api/batchScrape'
import BatchScrapePreviewPanel from '@/components/BatchScrapePreviewPanel.vue'
import TitleProvenance from '@/components/TitleProvenance.vue'

test('本地社区译名在点选前展示原始条目，点选事件保留译名证据', async () => {
  const candidate: ScrapeCandidate = {
    source: 'local', external_id: 'work_146598', title_zh: '十三机兵防卫圈', original_title: '十三機兵防衛圏',
    title_zh_kind: 'community', title_zh_source: 'bangumi',
    title_zh_evidence: [{ source: 'bangumi', external_id: '146598', locale: 'zh-CN' }],
    developer: '', rj_code: '', cover_url: '', aliases: [], relation: 'uncertain', score: 90, reasons: [],
  }
  const panel = mount(BatchScrapePreviewPanel, { props: {
    preview: {
      total: 1, ready: 0, needs_confirm: 1, skipped: 0, failed: 0, cancelled: false,
      items: [{
        project_id: 'p1', name: candidate.original_title, status: 'needs_confirm', reason: '请核对',
        proposed: {}, cover_url: '', candidates: [candidate], conflicts: [],
      }],
    },
    pickedCandidates: { p1: null }, selectedApplyCount: 0, running: false, taskState: null,
  } })
  expect(panel.text()).toContain('社区译名 · Bangumi · 146598 zh-CN')
  const radios = panel.findAll('input[type="radio"]')
  expect((radios[0].element as HTMLInputElement).checked).toBe(true)
  await radios[1].setValue()
  expect(panel.emitted('pick')).toEqual([['p1', candidate]])
  panel.unmount()
})

test('旧库与机翻有独立标识，出处随译名更新', async () => {
  const label = mount(TitleProvenance, { props: { item: { source: 'local', external_id: 'work_old' } } })
  expect(label.text()).toBe('译名性质未知 · 本地名称库 · work_old')
  await label.setProps({ item: { title_zh_kind: 'machine', title_zh_source: 'llm' } })
  expect(label.text()).toBe('机翻 · AI 生成')
  await label.setProps({ item: { title_zh_kind: 'official', source: 'steam', external_id: '3773380' } })
  expect(label.text()).toBe('官译 · Steam · 3773380')
  label.unmount()
})
