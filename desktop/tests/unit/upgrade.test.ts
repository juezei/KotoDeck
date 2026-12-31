// @vitest-environment jsdom
import { test, expect, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount, flushPromises } from '@vue/test-utils'
import ProjectInfoModal from '@/components/ProjectInfoModal.vue'
import DetailVersionsTab from '@/views/detail/DetailVersionsTab.vue'
import { upgradeProjectVersion } from '@/api/projects'
import { useAppStore } from '@/stores/app'

vi.mock('@/api/projects', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/projects')>(), upgradeProjectVersion: vi.fn(),
}))

test('升级失败后保留目标目录和关闭补译的选择，允许重试', async () => {
  setActivePinia(createPinia())
  vi.spyOn(useAppStore(), 'refreshStatus').mockResolvedValue()
  vi.mocked(upgradeProjectVersion).mockRejectedValueOnce(new Error('目录暂不可用'))
  const modal = mount(ProjectInfoModal, {
    props: { project: { id: 'demo', name: 'Demo', engine: 'renpy' } },
    global: { stubs: { ProjectMetadataLookup: true, ProjectVersionsSection: true } },
  })
  const dir = modal.get('input[placeholder*="新版游戏"]')
  await dir.setValue(' D:/Demo2 ')
  const label = modal.findAll('label').find(el => el.text().includes('增量翻译'))!
  await label.get('input').setValue(false)
  const submit = modal.findAll('button').find(b => b.text().includes('开始版本升级'))!
  await submit.trigger('click')
  await flushPromises()
  expect(modal.emitted('close')).toBeUndefined()
  await submit.trigger('click')
  await flushPromises()
  expect(upgradeProjectVersion).toHaveBeenCalledTimes(2)
  expect(upgradeProjectVersion).toHaveBeenLastCalledWith('demo', {
    new_game_dir: 'D:/Demo2', auto_extract: true, auto_translate: false, translate_only_added: false, auto_mount: true, migrate_saves: true,
  })
  expect(useAppStore().refreshStatus).toHaveBeenCalledTimes(1)
  modal.unmount()
})


test('旧官中字段不改变升级流水线的默认行为', async () => {
  setActivePinia(createPinia())
  vi.spyOn(useAppStore(), 'refreshStatus').mockResolvedValue()
  vi.mocked(upgradeProjectVersion).mockClear().mockResolvedValue({ task_id: 'task' })
  const modal = mount(ProjectInfoModal, {
    props: { project: { id: 'demo', name: 'Demo', game_dir: 'D:/Demo', engine: 'renpy', installations: [{
      id: 'official', game_dir: 'D:/Demo2', chinese_localization: {
        has_chinese: true, source: 'official', verified: true, reason: '发行说明', evidence: ['发行说明'],
      },
    }] } },
    global: { stubs: { ProjectMetadataLookup: true, ProjectVersionsSection: true } },
  })
  await modal.get('input[placeholder*="新版游戏"]').setValue('D:/Demo2')
  const checkbox = (text: string) => modal.findAll('label').find(label => label.text().includes(text))!.get('input')
  const extract = checkbox('自动提取新版原文')
  const translate = checkbox('增量翻译')
  expect((extract.element as HTMLInputElement).checked).toBe(true)
  expect((translate.element as HTMLInputElement).checked).toBe(true)
  await modal.findAll('button').find(button => button.text().includes('开始版本升级'))!.trigger('click')
  expect(upgradeProjectVersion).toHaveBeenLastCalledWith('demo', {
    new_game_dir: 'D:/Demo2', auto_extract: true, auto_translate: true, translate_only_added: true, auto_mount: true, migrate_saves: true,
  })
  modal.unmount()
})

test.each([
  { autoExtract: true, autoTranslate: true, enabled: true },
  { autoExtract: true, autoTranslate: false, enabled: false },
  { autoExtract: false, autoTranslate: true, enabled: false },
])('版本页仅在自动提取和补翻都启用时发送增量标记（$autoExtract / $autoTranslate）', async ({ autoExtract, autoTranslate, enabled }) => {
  setActivePinia(createPinia())
  vi.spyOn(useAppStore(), 'refreshStatus').mockResolvedValue()
  vi.mocked(upgradeProjectVersion).mockClear().mockResolvedValue({ task_id: 'task' })
  const tab = mount(DetailVersionsTab, {
    props: { project: { id: 'demo', name: 'Demo', engine: 'renpy' } },
    global: { stubs: { ProjectVersionsSection: true, ProjectLaunchOptionsSection: true, UpgradeDiffPreview: true } },
  })
  await tab.get('input[placeholder*="新版游戏"]').setValue('D:/Demo2')
  const checkbox = (text: string) => tab.findAll('label').find(label => label.text().includes(text))!.get('input')
  if (!autoTranslate) await checkbox('仅补翻新增文本').setValue(false)
  if (!autoExtract) await checkbox('自动提取新版原文').setValue(false)
  await tab.findAll('button').find(button => button.text().includes('启动一键版本升级'))!.trigger('click')
  expect(upgradeProjectVersion).toHaveBeenCalledWith('demo', {
    new_game_dir: 'D:/Demo2', migrate_saves: true, auto_extract: autoExtract,
    auto_translate: enabled, translate_only_added: enabled, auto_mount: autoExtract,
  })
  tab.unmount()
})
