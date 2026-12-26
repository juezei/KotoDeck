import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import * as client from '@/api/client'
import type { Decision, QualityPage, QueueFilter, QueueRow } from '@/api/qualityQueue'
import QualityQueue from '@/views/workbench/QualityQueue.vue'

const row: QueueRow = {
  src: 'はい。', dst: '', version: 'v1', state: 'pending', note: '', tags: ['memory', 'untranslated'],
  memory_dst: '是的。',
}

function page(state: Decision = 'pending'): QualityPage {
  return {
    page: 1, total: 1, items: [{ ...row, state }],
    states: { pending: 0, ignored: 0, done: 0, [state]: 1 },
    summary: {
      total: 1, translated: 0, coverage_pct: 0, qa_checked_at: null, qa_stale: false,
      counts: { failed: 0, qa: 0, memory: 1, untranslated: 1, locked: 0, google: 0, translated: 0 },
      can_mount: false, mounted: false, mount_ready: false, ocr_only: false, ocr_fallback: true,
    },
  }
}

const props = { projectId: '项目', active: true, revision: 0 }

beforeEach(() => {
  vi.restoreAllMocks()
  setActivePinia(createPinia())
})

test('损坏提示、统计口径和版本失效说明与候选译文可见，定位与复用保留原文', async () => {
  const warnings = ['quality_queue.json 格式异常，已跳过损坏的标记。', 'qa_report.json 格式异常，已跳过该文件。']
  vi.spyOn(client, 'apiRequest').mockResolvedValueOnce({ ...page(), warnings }).mockResolvedValue(page())
  const wrapper = mount(QualityQueue, { props })
  await flushPromises()
  expect(wrapper.get('[data-testid="quality-queue-warning"][role="status"]').text()).toBe(warnings.join(' '))
  expect(wrapper.text()).toContain('状态仅统计当前类型和搜索范围')
  expect(wrapper.text()).toContain('回到待处理')
  expect(wrapper.text()).toContain('记忆候选：是的。')
  expect(wrapper.text()).not.toContain('去流水线')
  for (const label of ['定位校对', '复用记忆']) {
    await wrapper.findAll('button').find(b => b.text() === label)!.trigger('click')
  }
  expect(wrapper.emitted('locate')).toEqual([[row]])
  expect(wrapper.emitted('reuse')).toEqual([[row.src]])
  await wrapper.setProps({ revision: 1 })
  await flushPromises()
  expect(wrapper.find('[data-testid="quality-queue-warning"]').exists()).toBe(false)
  wrapper.unmount()
})

test('类型、搜索、分页和重置将当前筛选发送给队列接口', async () => {
  const request = vi.spyOn(client, 'apiRequest').mockImplementation(async (_url, init) => {
    const filters: QueueFilter = JSON.parse(String(init?.body))
    return { ...page(), page: filters.page, total: 26 }
  })
  const wrapper = mount(QualityQueue, { props: { ...props, active: false } })
  expect(request).not.toHaveBeenCalled()
  await wrapper.setProps({ active: true })
  await flushPromises()
  await wrapper.get('[aria-label="队列类型"]').setValue('memory')
  await flushPromises()
  await wrapper.get('input').setValue('  はい  ')
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  await wrapper.findAll('button').find(b => b.text() === '下一页')!.trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('2 / 2')
  await wrapper.findAll('button').find(b => b.text() === '重置筛选')!.trigger('click')
  await flushPromises()
  const bodies = request.mock.calls.map(([, init]) => JSON.parse(String(init?.body)))
  expect(bodies[3]).toEqual({ kind: 'memory', state: 'pending', query: 'はい', page: 2, size: 25 })
  expect(bodies[4]).toEqual({ kind: 'all', state: 'all', query: '', page: 1, size: 25 })
  wrapper.unmount()
})

test('完成、重新打开和忽略携带当前版本及旧状态并刷新计数', async () => {
  let state: Decision = 'pending'
  const request = vi.spyOn(client, 'apiRequest').mockImplementation(async (_url, init) => {
    const { change } = JSON.parse(String(init?.body))
    if (!change) return page(state)
    state = change.state
    return { ok: true }
  })
  const wrapper = mount(QualityQueue, { props })
  await flushPromises()
  await wrapper.get('[aria-label="处理状态"]').setValue('all')
  await flushPromises()
  for (const [action, count] of [['完成', '已完成 1'], ['重新打开', '待处理 1'], ['忽略', '已忽略 1']]) {
    await wrapper.findAll('button').find(b => b.text() === action)!.trigger('click')
    await flushPromises()
    expect(wrapper.get('[aria-label="处理状态"]').text()).toContain(count)
  }
  const changes = request.mock.calls.map(([, init]) => JSON.parse(String(init?.body)).change).filter(Boolean)
  expect(changes).toEqual([
    { src: row.src, version: 'v1', previous: 'pending', state: 'done' },
    { src: row.src, version: 'v1', previous: 'done', state: 'pending' },
    { src: row.src, version: 'v1', previous: 'pending', state: 'ignored' },
  ])
  wrapper.unmount()
})
