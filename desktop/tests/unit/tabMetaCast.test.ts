import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { expect, test, vi } from 'vitest'
import type { ProjectSummary } from '@/api/client'
import { fetchGlossary, saveGlossary, type GlossaryItem } from '@/api/workbench'
import TabMeta from '@/views/workbench/TabMeta.vue'

vi.mock('@/api/workbench', () => ({
  fetchGlossary: vi.fn(), saveGlossary: vi.fn(), fetchTerms: async () => ({ terms: {} }),
}))
vi.mock('@/views/workbench/RulesPanel.vue', () => ({ default: { template: '<div />' } }))

async function open(cards: GlossaryItem[]) {
  vi.mocked(fetchGlossary).mockResolvedValue({ glossary: cards, revision: 'loaded' })
  vi.mocked(saveGlossary).mockResolvedValue({ result: { saved: cards.length } })
  const wrapper = mount(TabMeta, {
    props: { project: { id: 'test', engine: 'renpy', official_zh: true } as ProjectSummary, compact: true },
    global: { plugins: [createPinia()] },
  })
  await flushPromises()
  const button = (label: string) => wrapper.findAll('button').find(b => b.text() === label)!
  async function save() {
    await button('保存').trigger('click')
    await flushPromises()
    return vi.mocked(saveGlossary).mock.calls.at(-1)![1]
  }
  return { wrapper, button, save }
}

test('空变量同名卡独立保存，清空和改名按卡片跟踪', async () => {
  const { wrapper, button, save } = await open([])
  for (let i = 0; i < 2; i++) {
    await button('新增').trigger('click')
    await wrapper.findAll('[placeholder="原名"]')[i].setValue('凪')
  }
  const first = await save()
  const ids = first.map(row => row.card_id)
  expect(ids.every(Boolean)).toBe(true)
  expect(new Set(ids).size).toBe(2)
  await wrapper.findAll('[placeholder="原名"]')[0].setValue('')
  await wrapper.findAll('[placeholder="原名"]')[1].setValue('新名字')
  const second = await save()
  expect(second.map(row => row.card_id)).toEqual(ids)
  expect(second.map(row => row.name)).toEqual(['', '新名字'])
  expect(second.every(row => row.manual_name)).toBe(true)
  wrapper.unmount()
})

test('旧卡缺译名，提示原值冲突并保存清空的字段和手工别名', async () => {
  const item = { var: 'mc', name: '玩家原名', relations: '朋友', note: '旧备注', manual_aliases: ['hero'],
    field_conflicts: { name: 'Ryo' } } as GlossaryItem
  const { wrapper, button, save } = await open([item])
  expect(wrapper.text()).toContain('Ryo')
  expect(wrapper.text()).toContain('冲突')
  await button('保留原值').trigger('click')
  await wrapper.get('[placeholder="备注"]').setValue('')
  await wrapper.get('[placeholder="称谓关系"]').setValue('')
  await wrapper.get('[placeholder="以逗号分隔"]').setValue('')
  const [card] = await save()
  expect(card).toMatchObject({ name: '玩家原名', manual_name: true, note: '', relations: '', manual_aliases: [] })
  expect(card.manual_fields).toEqual(expect.arrayContaining(['name', 'note', 'relations', 'manual_aliases']))
  expect(vi.mocked(saveGlossary).mock.calls.at(-1)![2]).toBe('loaded')
  wrapper.unmount()
})

test('项目切换后迟到的保存回执不会替换新项目的卡片', async () => {
  const { wrapper, button } = await open([{ var: 'mc', name: 'Ryo', zh: '' }])
  let finish!: (result: Awaited<ReturnType<typeof saveGlossary>>) => void
  vi.mocked(saveGlossary).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  await wrapper.get('[placeholder="原名"]').setValue('手改')
  await button('保存').trigger('click')
  vi.mocked(fetchGlossary).mockResolvedValueOnce({ glossary: [{ name: '凪', zh: '小凪' }] })
  await wrapper.setProps({ project: { id: 'other', engine: 'tyrano' } as ProjectSummary })
  await flushPromises()
  finish({ result: { saved: 1 }, glossary: [{ name: '旧项目', zh: '' }] })
  await flushPromises()
  expect((wrapper.get('[placeholder="原名"]').element as HTMLInputElement).value).toBe('凪')
  wrapper.unmount()
})

test('保存冲突时保留草稿，重提通知也不会清空编辑', async () => {
  const { wrapper, save } = await open([{ var: 'mc', name: 'Ryo', zh: '' }])
  await wrapper.get('[placeholder="备注"]').setValue('未保存')
  vi.mocked(saveGlossary).mockRejectedValueOnce(new Error('人设已更新'))
  await save()
  await wrapper.setProps({ project: { ...wrapper.props('project'), last_extract_at: 99 } })
  await flushPromises()
  expect((wrapper.get('[placeholder="备注"]').element as HTMLInputElement).value).toBe('未保存')
  wrapper.unmount()
})
