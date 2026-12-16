// @vitest-environment jsdom
import { test, expect, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount, flushPromises } from '@vue/test-utils'
import TabExport from '@/views/workbench/TabExport.vue'
import { useToastStore } from '@/stores/toast'
import { importNtpack } from '@/api/workbench'

vi.mock('@/api/projects', async original => ({
  ...await original<typeof import('@/api/projects')>(),
  browsePath: vi.fn(async () => ({ path: 'test.ntpack' })),
}))
vi.mock('@/api/workbench', async original => ({
  ...await original<typeof import('@/api/workbench')>(),
  importNtpack: vi.fn(async () => ({ result: { backup_path: 'backup.ntpack' } })),
}))

test('完整恢复需确认，取消不导入，确认后回到默认合并', async () => {
  setActivePinia(createPinia())
  const toast = useToastStore()
  const wrapper = mount(TabExport, { props: { project: { id: 'sample', name: 'Demo', engine: 'renpy' } } })
  const submit = wrapper.findAll('button').find(el => el.text().includes('导入 .ntpack'))!
  const mode = wrapper.get('select')
  expect(mode.element.value).toBe('merge')
  await mode.setValue('restore')
  for (const allow of [false, true]) {
    await submit.trigger('click')
    await flushPromises()
    expect(toast.confirmState?.message).toContain('Demo')
    expect(importNtpack).not.toHaveBeenCalled()
    toast.resolveConfirm(allow)
    await flushPromises()
    if (!allow) expect(importNtpack).not.toHaveBeenCalled()
  }
  expect(importNtpack).toHaveBeenCalledExactlyOnceWith('sample', 'test.ntpack', 'restore', true)
  expect(mode.element.value).toBe('merge')
  wrapper.unmount()
})
